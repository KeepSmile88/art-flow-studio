#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import asyncio
import logging
import os
import sys
from pathlib import Path
os.environ['QT_API'] = 'pyside6'
if not getattr(sys, 'frozen', False):
    _entry_root = str(Path(__file__).resolve().parent)
    if _entry_root not in sys.path:
        sys.path.insert(0, _entry_root)
from flow_studio.common.app_meta import APP_NAME, APP_VERSION, ORG_NAME, format_version
from flow_studio.common.config_manager import AppDirs, ConfigManager
from flow_studio.common.instance_lock import InstanceLock, instance_lock_path
from flow_studio.common.run_log import RunLog
from flow_studio.common.vault import Vault, export_backup, import_backup
from flow_studio.core.account_pool import AccountPool, resolve_effective_cooldown_min
from flow_studio.core.browser_engine import BrowserEngine
from flow_studio.core.ledger_manager import Ledger
from flow_studio.core.login_manager import PageSnapshot, decide_login_action, is_logged_in_url, parse_account_lines, totp
from flow_studio.core.task_engine import TaskEngine
from flow_studio.platforms import get_meta
from flow_studio.services.api_and_mcp_server import ApiServer, create_app
from flow_studio.services.video_downloader import SubprocessJob, VideoDownloader
_log = logging.getLogger('flow_studio.main')

class AppContext:

    def __init__(self, root: str | Path | None=None):
        self.dirs = AppDirs(root)
        self.config = ConfigManager(self.dirs)
        self._bootstrap_runtime_bin_paths()
        try:
            from flow_studio.services.transcriber import reset_transcribe_shutdown
            from flow_studio.ui.ui_widgets import reset_background_calls
            reset_background_calls()
            reset_transcribe_shutdown()
        except Exception:
            _log.debug('后台调用标志重置失败', exc_info=True)
        from flow_studio.common import app_logging
        app_logging.setup_logging(self.dirs.log_dir, level=str(self.config.get('logging.level', 'INFO')), retention_days=int(self.config.get('logging.retention_days', 14)))
        self.log = RunLog(self.dirs.log_dir)
        app_logging.install_crash_handlers(self.dirs.log_dir, recent_provider=lambda: self.log.recent(20), crash_notify=self._notify_crash)
        app_logging.install_qt_message_handler()
        from flow_studio.core.app_db import AppDB
        self.db = AppDB(self.dirs.data_dir / 'flow_studio.db')
        self.ledger = Ledger(self.dirs.data_dir, db=self.db)
        _v0 = self.ledger.recover_on_startup()
        if any(_v0.values()):
            self.log.warn('重启恢复', str(_v0))
        self.pool = AccountPool(self.dirs.data_dir, default_cooldown_min=resolve_effective_cooldown_min(self.config.get), fail_cooldown_min=float(self.config.get('pool.fail_cooldown_minutes', 1)), rate_limit_base_min=float(self.config.get('pool.rate_limit_base_minutes', 2)), rate_limit_max_min=float(self.config.get('pool.rate_limit_max_minutes', 120)), quota_preference=str(self.config.get('platforms.vidu.quota_preference', 'offpeak_first')), db=self.db)
        self.vault = Vault(self.dirs.data_dir)
        self.browser = BrowserEngine(self.dirs, self.config.get, self.log)
        self.browser.account_lookup = self.pool.get
        self.browser.on_account_bound = self.pool.update
        self.browser.attached_profile_launcher = self._auto_launch_attached_account
        self.browser.plugin_profile_launcher = self.ensure_plugin_profile_tab
        self.engine = TaskEngine(self.dirs, self.config, self.ledger, self.pool, self.browser, self.log)
        self.downloader = VideoDownloader(self.dirs.bin_dir, self.config.get)
        from flow_studio.services.transfer_store import TransferStore
        self.transfers = TransferStore(self.dirs.data_dir / 'flow_studio.db', db=self.db)
        _v1 = self.transfers.recover_interrupted_downloads()
        if _v1:
            self.log.warn('重启恢复', f'采集下载遗留 downloading {_v1} 条已复位 failed，可重新下载')
        self.api: ApiServer | None = None
        from flow_studio.services.extension_bridge import ExtensionBridge
        self._manually_deleted_plugin_platforms: set[str] = set()
        self.extension_bridge = ExtensionBridge(enabled=bool(self.config.get('extension.enabled', True)), control=self.browser.control)
        self.extension_bridge.account_provider = self._list_plugin_account_keys
        self.extension_bridge.account_meta_provider = self._plugin_account_meta_map
        self.extension_bridge.on_instance_bound = self._on_plugin_instance_bound
        self.extension_bridge.auto_provision_handler = self._auto_provision_plugin_accounts
        self.extension_bridge.on_event_ingested = self._on_extension_event_ingested
        self.extension_bridge.on_account_online = self._on_plugin_account_online
        self.browser.extension_bridge = self.extension_bridge
        self.engine.extension_bridge = self.extension_bridge
        self.browser.on_event = self.engine.handle_browser_event
        from flow_studio.services.gdrive_upload import DriveUserManager, UploadDB
        self.drive_users = DriveUserManager(self.dirs.data_dir, vault=self.vault, config_get=self.config.get)
        self.upload_db = UploadDB(self.dirs.data_dir / 'flow_studio.db', db=self.db)
        self.mcp_service = None
        self.mcp_last_error: str = ''
        self.api_last_error: str = ''
        if self.ledger.count_state('PENDING'):
            self.engine.kick()

    def _bootstrap_runtime_bin_paths(self) -> None:
        try:
            from flow_studio.services.video_downloader import POSIX_SYSTEM_BIN_DIRS, ensure_system_binary_symlink
            _v1 = [_v4 for _v4 in os.environ.get('PATH', '').split(os.pathsep) if _v4]
            _v5 = {os.path.normcase(_v4) for _v4 in _v1}
            _v2 = [str(self.dirs.bin_dir)]
            if sys.platform != 'win32':
                _v2.extend((_v4 for _v4 in POSIX_SYSTEM_BIN_DIRS if Path(_v4).is_dir()))
            for _v0 in _v2:
                _v3 = os.path.normcase(_v0)
                if _v3 not in _v5:
                    _v1.append(_v0)
                    _v5.add(_v3)
            os.environ['PATH'] = os.pathsep.join(_v1)
            if sys.platform != 'win32':
                ensure_system_binary_symlink('ffmpeg', self.dirs.bin_dir)
        except Exception:
            _log.debug('初始化运行期二进制 PATH 与软链跳过', exc_info=True)

    def _notify_crash(self, crash_path, exc_text: str) -> None:
        from flow_studio.common.app_meta import NATIVE_CORE_PREVIEW_MSG, is_preview_stub, show_native_core_required_dialog
        if '_ExtStub' in str(exc_text) or is_preview_stub(getattr(self, 'engine', None)):
            self.log.info('源码预览模式提示', NATIVE_CORE_PREVIEW_MSG)
            try:
                from PySide6.QtCore import QTimer
                from PySide6.QtWidgets import QApplication
                app = QApplication.instance()
                if app is None or app.platformName() == 'offscreen':
                    return

                def show_preview():
                    show_native_core_required_dialog(app.activeWindow())
                QTimer.singleShot(0, app, show_preview)
            except Exception:
                _log.debug('可预期异常已忽略（_notify_crash preview）', exc_info=True)
            return
        self.log.error('程序异常已捕捉', f'{exc_text}；崩溃日志：{crash_path}')
        try:
            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance()
            if app is None:
                return
            if app.platformName() == 'offscreen':
                return

            def show():
                if app.activeWindow() is None:
                    return
                QMessageBox.warning(None, '程序出现异常', f'已捕捉异常：{exc_text}\n崩溃日志已写入：\n{crash_path}\n程序将尽量继续运行，请把该文件发给开发者定位。')
            QTimer.singleShot(0, app, show)
        except Exception:
            _log.debug('可预期异常已忽略（_notify_crash）', exc_info=True)

    def make_uploader(self, hash_check: bool | None=None, changed_policy: str | None=None, share_anyone: bool | None=None):
        from flow_studio.services.gdrive_upload import DriveUploader
        return DriveUploader(self.upload_db, log=self.log, concurrency=int(self.config.get('gdrive.concurrency', 2)), chunk_size=int(self.config.get('gdrive.chunk_size_mb', 8)) * 1024 * 1024, hash_check=bool(self.config.get('gdrive.hash_check', False)) if hash_check is None else hash_check, share_anyone=bool(self.config.get('gdrive.share_anyone', False)) if share_anyone is None else share_anyone, changed_policy=str(self.config.get('gdrive.changed_policy', 'overwrite')) if changed_policy is None else changed_policy)

    def start_mcp(self) -> bool:
        if self.mcp_service is not None and self.mcp_service.running:
            return True
        _v2 = str(self.config.get('mcp.transport', 'http'))
        if _v2 != 'http':
            self.log.warn('MCP 传输已自动切换', f'GUI 内不支持 {_v2} 传输，已改为 HTTP（配置 mcp.transport 已更新；stdio 请由 MCP 客户端拉起 main.py --mcp-stdio 子进程）')
            _v2 = 'http'
            self.config.set('mcp.transport', 'http')
        try:
            from flow_studio.services.mcp_server import McpHandlers, McpService
            _v1 = McpHandlers(self, drive=(self.drive_users, self.make_uploader()), readonly=lambda: bool(self.config.get('mcp.readonly', False)))
            self.mcp_service = McpService(_v1, transport=_v2, host=str(self.config.get('mcp.host', '127.0.0.1')), port=int(self.config.get('mcp.port', 8766)), token=lambda: str(self.config.get('mcp.token', '') or ''), allowed_extension_ids=lambda: list(self.config.get('extension.allowed_ids', []) or []), log=self.log)
            self.mcp_service.start()
            self.mcp_last_error = ''
            return True
        except Exception as _v0:
            self.mcp_last_error = str(_v0)
            self.log.error('MCP 接口启动失败', self.mcp_last_error)
            self.mcp_service = None
            return False

    def format_mcp_error_dialog(self) -> tuple[str, str]:
        _v1 = str(self.config.get('mcp.host', '127.0.0.1') or '127.0.0.1')
        _v3 = int(self.config.get('mcp.port', 8766) or 8766)
        _v4 = str(self.mcp_last_error or '未知启动错误').strip()
        low = _v4.lower()
        _v2 = any((kw in low for kw in ('监听失败', '被占用', 'address already in use', '10048', '10013', 'errno 98', 'errno 48')))
        if _v2:
            _v0 = _v3 + 10 if _v3 <= 65520 else 8776
            return ('MCP 接口启动失败（端口冲突）', f'MCP 接口未能启动：本地端口 {_v1}:{_v3} 已被其他程序占用（并非软件损坏）。\n\n解决方法（二选一）：\n1. 关闭占用 {_v3} 端口的其他程序或残留进程后，重新勾选「启用 MCP 接口」；\n2. 在「输出与接口 → MCP 接口」把「HTTP 端口」改为其他空闲端口（如 {_v0}），重新勾选「启用 MCP 接口」，再点一次「⚡ 一键直连配置 + 装技能」同步新端口即可。\n\n底层详情：{_v4}')
        return ('MCP 接口启动失败', f'MCP 接口未能启动（并非软件损坏）：\n{_v4}\n\n请前往「输出与接口 → MCP 接口」检查 HTTP 端口与令牌设置后重新勾选启用。')

    def stop_mcp(self) -> None:
        if self.mcp_service is not None:
            self.mcp_service.stop()
            self.mcp_service = None

    def _api_file_roots(self) -> list:
        _v4 = []
        _v1 = str(self.config.get('general.output_dir', '') or '')
        _v4.append(Path(_v1).expanduser() if _v1 else Path(self.dirs.data_dir) / 'output')
        from flow_studio.platforms import registered_platforms
        for _v3 in [_v2.id for _v2 in registered_platforms()]:
            _v5 = str(self.config.get(f'platforms.{_v3}.output_dir', '') or '')
            if _v5:
                _v4.append(Path(_v5).expanduser())
        _v4.append(Path(self.dirs.data_dir) / 'downloads')
        _v0 = str(self.config.get('downloader.output_dir', '') or '')
        if _v0:
            _v4.append(Path(_v0).expanduser())
        return _v4

    def start_api(self) -> bool:
        _v0 = create_app(lambda req: self.engine.submit_batch(req, actor='api'), self.engine.task_status, token=lambda: str(self.config.get('api.token', '') or ''), readonly=lambda: bool(self.config.get('api.readonly', False)), extension_bridge=self.extension_bridge, allowed_extension_ids=lambda: list(self.config.get('extension.allowed_ids', []) or []), allowed_file_roots=self._api_file_roots)
        self.api = ApiServer(_v0, host=self.config.get('api.host', '127.0.0.1'), port=int(self.config.get('api.port', 8765)))
        try:
            self.api.start()
        except Exception as _v1:
            self.log.error('本地 API 启动失败', str(_v1))
            self.api = None
            return False
        self.log.info(f'本地 API 已监听 {self.api.host}:{self.api.port}')
        return True

    def validate_credential(self, email: str, totp_secret: str) -> str:
        import re
        if email and (not re.match('^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$', email)):
            raise ValueError(f'邮箱格式不正确：{email}')
        _v2 = (totp_secret or '').strip()
        if not _v2:
            return ''
        from flow_studio.core.login_manager import extract_secret
        from flow_studio.core.login_manager import totp as totp_code
        _v1 = extract_secret(_v2)
        if len(_v1) < 16:
            raise ValueError('TOTP 密钥太短或含非法字符（应为 base32）')
        try:
            totp_code(_v1)
        except Exception as _v0:
            raise ValueError(f'TOTP 密钥不合法：{_v0}') from _v0
        return _v1

    def update_credential(self, platform: str, account_id: str, email: str, password: str, totp_secret: str) -> None:
        if not self.vault.unlocked:
            raise ValueError('保险库未解锁，先解锁再编辑凭据')
        _v1 = self.validate_credential(email, totp_secret)
        self.vault.set_credential(f'{platform}/{account_id}', {'email': email, 'password': password, 'totp_secret': _v1})
        _v0 = self.pool.get(platform, account_id)
        if _v0 is not None:
            _v0.email = email
            _v0.has_credentials = True
            self.pool.update(_v0)
        self.log.info('凭据已编辑', f'{platform}/{account_id}' + ('（无 2FA）' if not _v1 else ''))

    def _collect_external_reserved_ids(self, platform: str) -> set[str]:
        _v4: set[str] = set()
        _v3 = f'{platform}/'
        try:
            _v2 = self.dirs.profiles_dir / platform
            if _v2.is_dir():
                for _v0 in _v2.iterdir():
                    if _v0.is_dir():
                        _v4.add(_v0.name)
        except OSError:
            _log.debug('扫描残留配置档目录忽略异常：%s', platform, exc_info=True)
        _v5 = getattr(self, 'vault', None)
        if _v5 is not None and getattr(_v5, 'unlocked', False):
            try:
                for _v1 in _v5.keys():
                    if _v1.startswith(_v3):
                        _v4.add(_v1[len(_v3):])
            except Exception:
                _log.debug('扫描保险库残留键忽略异常：%s', platform, exc_info=True)
        return _v4

    def next_account_id(self, platform: str, extra_reserved=()) -> str:
        _v1 = self._collect_external_reserved_ids(platform)
        if extra_reserved:
            _v1.update((str(x) for x in extra_reserved if x))
        _v2 = getattr(self, 'vault', None)
        has_hint = getattr(_v2, 'has_key_hint', None)
        _v0 = (lambda cand_id: bool(has_hint(f'{platform}/{cand_id}'))) if callable(has_hint) else None
        return self.pool.next_account_id(platform, extra_reserved=_v1, is_id_reserved=_v0)

    def import_credentials(self, text: str, platform: str='flow', mode: str='overwrite') -> int:
        from flow_studio.core.account_pool import Account
        if not self.vault.unlocked:
            raise ValueError('保险库未解锁，先解锁再批量导入凭据')
        _v6 = parse_account_lines(text)
        _v5 = {_v0.email: _v0 for _v0 in self.pool.list(platform)}
        _v2: set[str] = set()
        _v11: dict[str, dict] = {}
        _v12 = []
        for _v7 in _v6:
            _v1 = _v5.get(_v7.email)
            if _v1 is None:
                from flow_studio.core.account_pool import new_account_defaults
                _v9 = self.next_account_id(platform, extra_reserved=_v2)
                _v2.add(_v9)
                _v4 = new_account_defaults(platform, self.config.get)
                _v1 = Account(id=_v9, platform=platform, label=_v7.email, email=_v7.email, **_v4)
                self.pool.add(_v1)
                _v5[_v7.email] = _v1
            _v3 = {'email': _v7.email, 'password': _v7.password, 'totp_secret': _v7.totp_secret}
            if mode == 'merge':
                _v10 = _v11.get(f'{platform}/{_v1.id}') or self.vault.get_credential(f'{platform}/{_v1.id}') or {}
                for _v8, _v13 in _v10.items():
                    if _v13 and (not _v3.get(_v8)):
                        _v3[_v8] = _v13
                    elif _v13 and _v8 != 'email':
                        _v3[_v8] = _v13
            _v11[f'{platform}/{_v1.id}'] = _v3
            _v1.has_credentials = True
            _v1.email = _v7.email
            _v12.append(_v1)
        self.vault.set_credentials(_v11)
        for _v1 in _v12:
            self.pool.update(_v1)
        return len(_v6)

    def unlock_vault(self, password: str) -> int:
        self.vault.unlock(password)
        try:
            self.pool.record_historical_keys(self.vault.keys())
        except Exception:
            _log.debug('同步保险库历史账号序号水位忽略异常', exc_info=True)
        _v0 = self.db.migrate_secrets(self.vault)
        if _v0:
            self.log.info(f'历史凭据密文已迁移重加密 {_v0} 条')
        return _v0

    def export_backup(self, password: str) -> Path:
        if self.vault.exists and (not self.vault.unlocked):
            raise ValueError('保险库未解锁：请先在账号池解锁保险库再导出备份（未解锁导出的是无凭据空壳包，跨机无法恢复）')
        _v6 = {}
        _v7 = []
        _v2 = {}
        if self.vault.unlocked:
            self.db.migrate_secrets(self.vault)
            for _v3 in self.db.secret_ciphertexts():
                try:
                    _v8 = self.db.get_secret(_v3, self.vault)
                except Exception:
                    self.log.warn(f'备份导出跳过不可解 secret：{_v3}')
                    _v7.append(_v3)
                    continue
                if _v8 is not None:
                    _v6[_v3] = _v8
            for _v3 in self.vault.keys():
                try:
                    _v1 = self.vault.get_credential(_v3)
                except Exception:
                    self.log.warn(f'备份导出跳过不可读凭据：{_v3}')
                    _v7.append(_v3)
                    continue
                if _v1 is not None:
                    _v2[_v3] = _v1
        _v5 = {'accounts': [_v0.__dict__ for _v0 in self.pool.list()], 'credentials': _v2, 'config': self.config.as_dict(), 'database': {'tasks': self.db.load_tasks(), 'accounts': self.db.load_accounts(), 'naming_schemes': self.db.naming_schemes(), 'secret_keys': self.db.secret_keys(), 'secrets': _v6, 'skipped_secret_keys': _v7}}
        _v4 = self.dirs.data_dir / 'flow_studio_backup.enc'
        _v4.write_bytes(export_backup(password, _v5))
        return _v4

    def import_backup_file(self, password: str, path: str | Path) -> dict:
        return import_backup(password, Path(path).read_bytes())

    def set_browsers_visible(self, visible: bool) -> None:
        self.browser.submit(self.browser.set_all_visible(visible))

    def toggle_browser_visible(self, account) -> None:
        if self._is_plugin_channel(account):
            self._plugin_cmd_async(account, 'focus_tab', '显示浏览器（置前）', '已把该浏览器标签置前')
            return

        async def _run():
            _v0 = await self.browser.open_session(account.platform, account.id)
            if getattr(account, 'is_attached', False):
                await self.browser.set_visible(_v0, True)
            else:
                await self.browser.set_visible(_v0, not _v0.visible)
        self.browser.submit(_run())

    def scan_cdp_browsers(self) -> list[dict]:
        from flow_studio.core import attach as attach_mod
        _v0 = attach_mod.parse_scan_ports(self.config.get('browser.attach_scan_ports', ''))
        return attach_mod.scan_cdp_ports(_v0)

    def launch_attached_chrome(self, port: int, url: str='', wait_sec: float=5.0) -> dict:
        import subprocess
        from flow_studio.core import attach as attach_mod
        if not attach_mod.valid_port(port):
            return {'ok': False, 'message': f'端口不合法：{port}', 'command': ''}
        if attach_mod.probe_cdp(port):
            return {'ok': False, 'message': f'端口 {port} 已有 CDP 浏览器在运行，直接填该端口接入即可', 'command': ''}
        if attach_mod.port_in_use(port):
            return {'ok': False, 'message': f'端口 {port} 已被其他程序占用，换一个端口', 'command': ''}
        _v3 = attach_mod.find_chrome_executable(str(self.config.get('browser.attach_chrome_path', '') or ''))
        if not _v3:
            return {'ok': False, 'message': '未探测到已装 Chrome：设置页「浏览器」组填 Chrome 路径，或手动带 --remote-debugging-port 启动后填端口接入', 'command': ''}
        _v5 = self.dirs.data_dir / 'attached_profiles' / f'port_{int(port)}'
        _v5.mkdir(parents=True, exist_ok=True)
        _v0 = attach_mod.chrome_launch_command(_v3, port, _v5, url)
        _v6 = attach_mod.launch_script_text(_v0)
        try:
            _v4 = {}
            if sys.platform.startswith('win'):
                _v4['creationflags'] = subprocess.CREATE_NO_WINDOW
            subprocess.Popen(_v0, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_v4)
        except OSError as _v2:
            return {'ok': False, 'message': f'启动 Chrome 失败：{_v2}', 'command': _v6}
        import time
        _v1 = time.time() + max(0.0, wait_sec)
        while True:
            if attach_mod.probe_cdp(port):
                break
            if time.time() >= _v1:
                return {'ok': False, 'message': f'已发出启动，但端口 {port} 未监听调试服务：常见原因是该独立 profile已有 Chrome 窗口在跑（新进程被合并，调试端口没开）——关掉那个窗口再点一键启动；或 Chrome 还在启动中，稍等几秒用「自动探测端口」确认。' + attach_mod.CDP_SECURITY_NOTE, 'command': _v6}
            time.sleep(0.25)
        self.log.info('已启动带调试端口的 Chrome', f'端口 {port}，profile {_v5}')
        return {'ok': True, 'message': f'已启动 Chrome（调试端口 {port}，仅本机）；在该窗口登录平台后，账号填此端口即可复用。' + attach_mod.CDP_SECURITY_NOTE, 'command': _v6}

    def launch_attached_profile(self, port: int, user_data_dir: str, profile_dir: str, wait_sec: float=8.0, *, url: str='', attach_mode: str='plugin') -> dict:
        import subprocess
        import time
        from flow_studio.core import attach as attach_mod
        try:
            _v0 = attach_mod._safe_profile_subdir_name(profile_dir or 'Default')
        except ValueError as _v3:
            return {'ok': False, 'message': str(_v3)}
        _v7 = str(attach_mode or 'plugin').strip().lower()
        _v5 = attach_mod.find_chrome_executable(str(self.config.get('browser.attach_chrome_path', '') or ''))
        if _v7 == 'plugin':
            if not _v5:
                return {'ok': False, 'message': '未探测到已装 Chrome：设置页「浏览器」组填 Chrome 路径后重试'}
            _v1 = attach_mod.chrome_normal_profile_command(_v5, user_data_dir, _v0, url)
            try:
                _v6 = {}
                if sys.platform.startswith('win'):
                    _v6['creationflags'] = subprocess.CREATE_NO_WINDOW
                subprocess.Popen(_v1, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_v6)
            except OSError as _v3:
                return {'ok': False, 'message': f'打开配置档窗口失败：{_v3}'}
            return {'ok': True, 'effective_user_data_dir': str(user_data_dir or ''), 'message': f'已打开配置档 {_v0}（插件通道）：无需调试端口、不复制配置档数据；确认该窗口已加载 extension/ 配套插件并打开已登录平台页即可自动复用'}
        if not attach_mod.valid_port(port):
            return {'ok': False, 'message': f'端口不合法：{port}'}
        if attach_mod.probe_cdp(port):
            return {'ok': True, 'effective_user_data_dir': str(user_data_dir or ''), 'message': f'端口 {port} 已有 CDP 浏览器在运行，直接绑定接入即可'}
        _v4 = str(user_data_dir or '').strip()
        if not _v4 or attach_mod.is_default_chrome_user_data_dir(_v4) or attach_mod.profile_in_use(_v4):
            return {'ok': False, 'refused_default_profile': True, 'effective_user_data_dir': _v4, 'message': '安全保护已拦截：系统默认或正在运行的 Chrome 配置档包含全站 Cookie 与保存的密码，禁止复制配置档数据或暴露无鉴权 CDP 调试端口。请直接使用「插件通道（主推）」（无需调试端口、不复制任何文件），或点击「一键启动带调试端口的 Chrome」使用全新空白独立目录单独登录生图站点。'}
        if attach_mod.port_in_use(port):
            return {'ok': False, 'message': f'端口 {port} 已被其他程序占用，换一个端口'}
        if not _v5:
            return {'ok': False, 'message': '未探测到已装 Chrome：设置页「浏览器」组填 Chrome 路径后重试'}
        _v1 = attach_mod.chrome_profile_launch_command(_v5, port, _v4, _v0, url)
        try:
            _v6 = {}
            if sys.platform.startswith('win'):
                _v6['creationflags'] = subprocess.CREATE_NO_WINDOW
            subprocess.Popen(_v1, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_v6)
        except OSError as _v3:
            return {'ok': False, 'message': f'启动 Chrome 失败：{_v3}'}
        _v2 = time.time() + max(0.0, wait_sec)
        while True:
            if attach_mod.probe_cdp(port):
                return {'ok': True, 'isolated': False, 'seeded': False, 'effective_user_data_dir': _v4, 'message': f'已以独立配置档 {_v0} 启动 Chrome（调试端口 {port}）。' + attach_mod.CDP_SECURITY_NOTE}
            if time.time() >= _v2:
                return {'ok': False, 'effective_user_data_dir': _v4, 'message': f'已发出启动，但端口 {port} 在 {wait_sec:.0f} 秒内未响应调试服务：请确认该独立配置档无残留窗口占用，或改用「插件通道（主推）」。'}
            time.sleep(0.25)
    feedback = None
    clipboard_setter = None

    def copy_api_token_to_clipboard(self) -> bool:
        tok = str(self.config.get('api.token', '') or '').strip()
        if not tok:
            return False
        if callable(self.clipboard_setter):
            try:
                return bool(self.clipboard_setter(tok))
            except Exception:
                _log.debug('clipboard_setter 调用失败', exc_info=True)
        try:
            from PySide6.QtCore import QThread, QTimer
            from PySide6.QtGui import QGuiApplication
            from flow_studio.ui.ui_widgets import set_clipboard_sensitive_text
            _v0 = QGuiApplication.instance()
            if _v0 is None:
                return False
            if QThread.currentThread() == _v0.thread():
                return set_clipboard_sensitive_text(tok)
            QTimer.singleShot(0, _v0, lambda: set_clipboard_sensitive_text(tok))
            return True
        except Exception:
            _log.debug('跨线程写入 Qt 剪贴板忽略异常', exc_info=True)
            return False

    def _feedback(self, title: str, msg: str, ok: bool) -> None:
        (self.log.info if ok else self.log.error)(title, msg)
        if self.feedback is not None:
            try:
                self.feedback(title, msg, ok)
            except Exception:
                _log.debug('可预期异常已忽略（_feedback）', exc_info=True)

    def _list_plugin_account_keys(self) -> list[str]:
        return [f'{_v0.platform}/{_v0.id}' for _v0 in self.pool.list() if getattr(_v0, 'is_attached', False) and getattr(_v0, 'attach_mode', 'plugin') == 'plugin']

    def _plugin_account_meta_map(self) -> dict[str, dict]:
        _v2: dict[str, dict] = {}
        for _v0 in self.pool.list():
            if not (getattr(_v0, 'is_attached', False) and getattr(_v0, 'attach_mode', 'plugin') == 'plugin'):
                continue
            _v1 = f'{_v0.platform}/{_v0.id}'
            _v2[_v1] = {'profile_pinned': bool(str(getattr(_v0, 'chrome_profile_dir', '') or '').strip()), 'instance_id': str(getattr(_v0, 'plugin_instance_id', '') or '').strip()}
        return _v2

    def _on_plugin_instance_bound(self, account_key: str, instance_id: str, explicit: bool=False) -> None:
        _ = explicit
        import time as _time
        _v4 = str(account_key or '').strip()
        _v3 = str(instance_id or '').strip()
        if '/' not in _v4 or not _v3:
            return
        _v6, _v1 = _v4.split('/', 1)
        _v5 = self._pending_browser_switches().pop(_v4, None)
        with self.pool._lock:
            _v0 = self.pool.get(_v6, _v1)
            if _v0 is None:
                return
            _v2 = False
            if getattr(_v0, 'plugin_instance_id', '') != _v3:
                _v0.plugin_instance_id = _v3
                _v2 = True
            if _v5 and _v5['expires_at'] >= _time.time() and (_v3 != _v5['old_owner']) and getattr(_v0, 'chrome_profile_dir', ''):
                _v0.chrome_profile_dir = ''
                _v0.chrome_user_data_dir = ''
                _v2 = True
            if _v2:
                self.pool.update(_v0)

    def _pending_browser_switches(self) -> dict:
        return self.__dict__.setdefault('_browser_switch_pending', {})

    def _on_plugin_account_online(self, account_key: str) -> None:
        _v0 = str(account_key or '').strip()
        if '/' not in _v0:
            return
        if self.ledger.count_state('PENDING'):
            self.engine.kick()

    def sync_pool_cooldown_config(self) -> int:
        _v0 = self.pool.configure_cooldowns(default_cooldown_min=resolve_effective_cooldown_min(self.config.get), fail_cooldown_min=float(self.config.get('pool.fail_cooldown_minutes', 1) or 0), rate_limit_base_min=float(self.config.get('pool.rate_limit_base_minutes', 2) or 2), rate_limit_max_min=float(self.config.get('pool.rate_limit_max_minutes', 120) or 120))
        if self.ledger.count_state('PENDING'):
            self.engine.kick()
        return _v0

    def ensure_plugin_profile_tab(self, account, *, force_open: bool=False, wait_bind_sec: float=0.0) -> dict:
        import time as _time
        from flow_studio.core import attach as attach_mod
        if account is None or not self._is_plugin_channel(account):
            return {'ok': False, 'launched': False}
        _v10 = str(getattr(account, 'chrome_profile_dir', '') or '').strip()
        if not _v10:
            return {'ok': False, 'launched': False}
        _v8 = f'{account.platform}/{account.id}'
        _v3 = getattr(self, 'extension_bridge', None)
        _v2 = (_v3.bound_instance_of(_v8) if _v3 is not None else '') or str(getattr(account, 'plugin_instance_id', '') or '').strip()
        if _v2 and (not force_open):
            return {'ok': True, 'launched': False, 'instance_id': _v2}
        _v12 = str(getattr(account, 'chrome_user_data_dir', '') or '').strip() or str(self.config.get('browser.chrome_user_data_dir', '') or '').strip()
        if not _v12:
            _v6 = attach_mod.chrome_user_data_dirs()
            _v12 = str(_v6[0]) if _v6 else ''
        _v9 = get_meta(account.platform)
        _v7 = str(self.config.get(f'platforms.{account.platform}.url', '') or '') or _v9.home_url
        self._pending_browser_switches().pop(_v8, None)
        _v0 = _v3.authorize_account_rebind(_v8) if _v3 is not None and hasattr(_v3, 'authorize_account_rebind') else ''
        _v1 = attach_mod.append_fs_account_param(_v7, _v8, bind_token=_v0)
        _v11 = self.launch_attached_profile(0, _v12, _v10, url=_v1, attach_mode='plugin')
        if _v11.get('ok') and wait_bind_sec > 0 and (_v3 is not None):
            _v5 = _time.time() + float(wait_bind_sec)
            while _time.time() < _v5:
                _v4 = _v3.bound_instance_of(_v8)
                if _v4:
                    return {'ok': True, 'launched': True, 'instance_id': _v4}
                _time.sleep(0.15)
        return {'ok': bool(_v11.get('ok')), 'launched': bool(_v11.get('ok')), **_v11}

    def _match_chrome_profile_by_user(self, browser_user: str) -> tuple[str, str]:
        _v1 = str(browser_user or '').strip().lower()
        if not _v1 or '@' not in _v1:
            return ('', '')
        _v0 = _v1
        if '<' in _v1 and '>' in _v1:
            _v2 = _v1.split('<', 1)[1].split('>', 1)[0].strip()
            if '@' in _v2:
                _v0 = _v2
        try:
            from flow_studio.core import attach as attach_mod
            _v7 = str(self.config.get('browser.chrome_user_data_dir', '') or '').strip() or None
            for _v6 in attach_mod.list_chrome_profiles(_v7):
                _v4 = str(_v6.get('email') or '').strip().lower()
                if _v4 and (_v4 == _v0 or _v4 == _v1):
                    _v5 = str(_v6.get('name') or '').strip()
                    _v3 = str(_v6.get('dir') or '').strip()
                    if _v5 or _v3:
                        return (_v5, _v3)
        except Exception:
            pass
        return ('', '')

    def _match_chrome_profile_name_by_user(self, browser_user: str) -> str:
        _v1, _v0 = self._match_chrome_profile_by_user(browser_user)
        return _v1

    def _sync_account_browser_user(self, account, meta_name: str, browser_user: str) -> bool:
        _v8 = str(browser_user or '').strip()[:64]
        if not _v8:
            return False
        _v6 = self._match_chrome_profile_name_by_user(_v8)
        _v3 = (f'{_v6} ({_v8})' if _v6 and _v6.lower() not in _v8.lower() else _v8)[:64]
        _v0 = False
        if getattr(account, 'browser_name', '') != _v3:
            account.browser_name = _v3
            _v0 = True
        _v1 = str(getattr(account, 'label', '') or '').strip()
        _v2 = f'浏览器插件 ({meta_name})'
        _v4 = str(getattr(account, 'plugin_instance_id', '') or '').strip()
        _v5 = f'浏览器插件 ({meta_name} · {_v4})' if _v4 else ''
        if _v1 in ('', account.id, _v2, _v5):
            _v7 = f'浏览器插件 ({meta_name} · {_v3})'
            if _v1 != _v7:
                account.label = _v7
                _v0 = True
        return _v0

    def _url_matches_platform_hosts(self, plat: str, url: str, meta) -> bool:
        import urllib.parse
        try:
            host = (urllib.parse.urlparse(url).hostname or '').strip().lower()
        except Exception:
            _log.debug('插件上报 URL 解析忽略：%s', url[:64])
            return False
        if not host:
            return False
        _v0 = {str(_v3).strip().lower() for _v3 in meta.hosts or () if _v3}
        _v2 = str(self.config.get(f'platforms.{plat}.url', '') or '')
        if _v2:
            try:
                _v1 = (urllib.parse.urlparse(_v2).hostname or '').strip().lower()
                if _v1:
                    _v0.add(_v1)
            except Exception:
                _log.debug('自定义平台 URL 解析忽略：%s', _v2)
        return any((host == _v3 or host.endswith('.' + _v3) for _v3 in _v0))

    def _auto_provision_plugin_accounts(self, tabs: list[dict], *, explicit: bool=False, instance_id: str='') -> list[str]:
        import time as _time
        from flow_studio.core.account_pool import Account, new_account_defaults
        from flow_studio.core.login_manager import is_login_page_url
        from flow_studio.platforms import get_meta
        _v14 = str(instance_id or '').strip()
        _v11 = getattr(self, 'extension_bridge', None)
        _v15: list[str] = []
        _v16: list[tuple[str, str, str]] = []
        _v47 = False
        for _v24 in tabs or []:
            if not isinstance(_v24, dict):
                continue
            _v36 = str(_v24.get('platform') or '').strip().lower()
            _v46 = str(_v24.get('url') or '').strip()
            _v9 = str(_v24.get('browser_user') or '').strip()[:64]
            if not _v36 or not _v46:
                continue
            if _v24.get('logged_in') is not True:
                continue
            if is_login_page_url(_v46):
                continue
            try:
                _v31 = get_meta(_v36)
            except Exception:
                _log.debug('未知平台跳过自动入池：%s', _v36, exc_info=True)
                continue
            if _v31.is_cli:
                continue
            if not self._url_matches_platform_hosts(_v36, _v46, _v31):
                continue
            _v22 = self._collect_external_reserved_ids(_v36)
            _v30: dict[str, str] = {}
            if _v11 is not None:
                for _v12 in self.pool.list(_v36):
                    _v13 = f'{_v36}/{_v12.id}'
                    _v30[_v13] = _v11.bound_instance_of(_v13)
            with self.pool._lock:
                _v45 = getattr(self, '_manually_deleted_plugin_platforms', None)
                if _v45 is None:
                    _v45 = set()
                    self._manually_deleted_plugin_platforms = _v45
                if explicit:
                    _v45.discard(_v36)
                    self.pool.set_plugin_auto_suppressed(_v36, False)
                _v21 = self.pool.list(_v36)
                _v37 = [_v0 for _v0 in _v21 if getattr(_v0, 'is_attached', False) and getattr(_v0, 'attach_mode', 'plugin') == 'plugin']
                _v39 = []
                _v10 = _v9.lower()
                _v20 = ''
                if '<' in _v10 and '>' in _v10:
                    _v20 = _v10.split('<', 1)[1].split('>', 1)[0].strip()
                elif '@' in _v10 and ' ' not in _v10:
                    _v20 = _v10
                _v29, _v28 = self._match_chrome_profile_by_user(_v9)
                _v33 = _v28.strip().lower()
                _v34 = _v29.strip().lower()
                for _v0 in _v37:
                    _v8 = f'{_v36}/{_v0.id}'
                    _v35 = str(getattr(_v0, 'plugin_instance_id', '') or '').strip() or _v30.get(_v8, '')
                    _v4 = str(getattr(_v0, 'chrome_profile_dir', '') or '').strip().lower()
                    _v38 = bool(_v4)
                    _v2 = str(getattr(_v0, 'email', '') or '').strip().lower()
                    _v1 = str(getattr(_v0, 'browser_name', '') or '').strip().lower()
                    _v3 = str(getattr(_v0, 'label', '') or '').strip().lower()
                    _v41 = bool(_v33 and _v4 and (_v33 == _v4) or (_v34 and _v3 and (_v34 == _v3)))
                    _v40 = bool(_v41 or (_v20 and (_v20 == _v2 or _v20 in _v1)) or (_v10 and _v1 and (_v10 == _v1)))
                    if _v14:
                        if _v35 == _v14:
                            _v39.append(_v0)
                        elif not _v35 and (not _v38 or _v40):
                            _v39.append(_v0)
                    elif not _v38 or _v40:
                        _v39.append(_v0)
                if _v39:
                    for _v5 in _v39:
                        _v18 = False
                        if _v14 and (not getattr(_v5, 'plugin_instance_id', '')):
                            _v5.plugin_instance_id = _v14
                            _v18 = True
                        if _v9 and self._sync_account_browser_user(_v5, _v31.name, _v9):
                            _v18 = True
                        if _v18:
                            self.pool.update(_v5)
                        if _v5.status != 'busy' and (not _v5.logged_in):
                            if self.pool.set_logged_in(_v5, True, '插件自动发现'):
                                _v47 = True
                    continue
                if not explicit and (_v36 in _v45 or self.pool.is_plugin_auto_suppressed(_v36)):
                    continue
                _v7 = self.next_account_id(_v36, extra_reserved=_v22)
                _v17 = new_account_defaults(_v36, self.config.get)
                _v27 = self._match_chrome_profile_name_by_user(_v9)
                _v19 = (f'{_v27} ({_v9})' if _v27 and _v9 and (_v27.lower() not in _v9.lower()) else _v9)[:64]
                if _v19:
                    _v26 = f'浏览器插件 ({_v31.name} · {_v19})'
                elif _v14 and _v37:
                    _v26 = f'浏览器插件 ({_v31.name} · {_v14})'
                else:
                    _v26 = f'浏览器插件 ({_v31.name})'
                _v23 = '默认分组'
                if _v14:
                    for _v43 in self.pool.list():
                        if str(getattr(_v43, 'plugin_instance_id', '') or '').strip() == _v14:
                            _v44 = str(getattr(_v43, 'folder', '') or '').strip()
                            if _v44:
                                _v23 = _v44
                                break
                _v6 = Account(id=_v7, platform=_v36, label=_v26, folder=_v23, source='attached', cdp_port=0, attach_mode='plugin', plugin_instance_id=_v14, browser_name=_v19, bound_url=_v46[:512], logged_in=True, login_checked_at=_time.time(), login_source='插件自动发现', **_v17)
                self.pool.add(_v6)
                _v25 = f'{_v36}/{_v7}'
                _v15.append(_v25)
                _v16.append((_v25, _v31.name, _v46[:96]))
                _v47 = True
        for _v25, _v32, _v42 in _v16:
            self.log.info('插件自动发现已登录浏览器账号并入池', f'{_v25}（{_v32}：{_v42}）')
        if _v47 and self.ledger.count_state('PENDING'):
            self.engine.kick()
        return _v15

    def _on_extension_event_ingested(self, event: dict) -> None:
        _v11 = event or {}
        _v0 = str(_v11.get('account') or '').strip()
        _v10 = str(_v11.get('type') or '').strip()
        _v7 = _v11.get('data') or {}
        from flow_studio.platforms import registered_platforms
        _v5 = {_v12.id for _v12 in registered_platforms() if not _v12.is_cli}
        if '/' not in _v0:
            _v14 = str(_v11.get('platform') or '').strip().lower()
            _v17 = str(_v11.get('url') or '').strip()
            _v3 = str(_v7.get('browser_user') or '').strip()[:64]
            if _v14 in _v5 and _v17 and (_v10 != 'anomaly') and (_v7.get('logged_in') is True):
                self._auto_provision_plugin_accounts([{'platform': _v14, 'url': _v17, 'logged_in': True, 'browser_user': _v3}], explicit=False, instance_id=str(_v11.get('instance_id') or '').strip())
            return
        _v15, _v2 = _v0.split('/', 1)
        _v1 = self.pool.get(_v15, _v2)
        if _v1 is None:
            _v17 = str(_v11.get('url') or '').strip()
            _v3 = str(_v7.get('browser_user') or '').strip()[:64]
            if _v15 in _v5 and _v17 and (_v10 != 'anomaly') and (_v7.get('logged_in') is True):
                self._auto_provision_plugin_accounts([{'platform': _v15, 'url': _v17, 'logged_in': True, 'browser_user': _v3}], explicit=False, instance_id=str(_v11.get('instance_id') or '').strip())
            return
        _v4 = str(_v7.get('browser_user') or '').strip()[:64]
        if _v4 and getattr(_v1, 'is_attached', False):
            try:
                from flow_studio.platforms import get_meta as _gm
                _v13 = _gm(_v15).name
            except Exception:
                _v13 = _v15.upper()
            with self.pool._lock:
                if self._sync_account_browser_user(_v1, _v13, _v4):
                    self.pool.update(_v1)
        if _v1.status == 'busy':
            return
        _v8 = getattr(self.engine, '_detect_login', None)
        if not callable(_v8):
            return
        _v9, _v16 = _v8(_v1)
        if _v9 is None:
            return
        _v18 = _v1.logged_in
        _v6 = self.pool.set_logged_in(_v1, _v9, _v16)
        if _v6 and _v9 and (not _v18):
            self.log.info('插件心跳确认浏览器已登录，进轮换队列', account=_v0)
            if self.ledger.count_state('PENDING'):
                self.engine.kick()

    @staticmethod
    def _is_plugin_channel(account) -> bool:
        return getattr(account, 'is_attached', False) and getattr(account, 'attach_mode', 'plugin') == 'plugin'

    def _plugin_cmd_async(self, account, method, title, ok_msg, timeout=10):
        import threading
        key = f'{account.platform}/{account.id}'
        has_profile = bool(str(getattr(account, 'chrome_profile_dir', '') or '').strip())

        def _run():
            try:
                if has_profile:
                    self.ensure_plugin_profile_tab(account, force_open=False, wait_bind_sec=3.5)
                self.extension_bridge.wait_command(key, method, {}, '', timeout)
                self._feedback(title, ok_msg, True)
            except Exception as _v2:
                _v0 = getattr(_v2, 'code', '')
                if has_profile and _v0 in ('channel_timeout', 'channel_unclaimed'):
                    _v3 = self.ensure_plugin_profile_tab(account, force_open=True, wait_bind_sec=4.0)
                    if _v3.get('instance_id'):
                        try:
                            self.extension_bridge.wait_command(key, method, {}, '', timeout)
                            self._feedback(title, ok_msg, True)
                            return
                        except Exception as _v4:
                            _v2 = _v4
                            _v0 = getattr(_v2, 'code', '')
                    elif _v3.get('ok'):
                        self._feedback(title, f"已唤醒配置档窗口 {getattr(account, 'chrome_profile_dir', '')}，请确认该窗口已启用 extension/ 插件并已填 API Token。", False)
                        return
                if _v0 == 'auth_failed':
                    _v1 = self.copy_api_token_to_clipboard()
                    _v5 = '（已自动将当前主程序 API Token 复制到剪贴板，直接点浏览器插件图标 Ctrl+V 粘贴保存即可！）' if _v1 else '（请右键此账号点「复制插件 API Token」，或到「输出与接口」页复制 API Token 粘贴到插件保存！）'
                    self._feedback(title, f'{_v2}\n{_v5}', False)
                else:
                    self._feedback(title, f'{_v2}\n引导：① 若刚更新插件，在 chrome://extensions 点一下该插件的刷新按钮 ↻（无需刷新网页，会自动发现并绑定已打开的对应平台标签页）；② 点浏览器右上角插件图标确认已填 API Token（可右键此账号点「复制插件 API Token」）；③ 或改用 CDP 通道。', False)
        threading.Thread(target=_run, daemon=True, name='plugin-cmd').start()

    def rebind_attached(self, account) -> None:
        if getattr(account, 'attach_mode', 'plugin') == 'plugin':
            if str(getattr(account, 'chrome_profile_dir', '') or '').strip():
                self.ensure_plugin_profile_tab(account, force_open=True)
            self._plugin_cmd_async(account, 'ping', '重新绑定标签', '插件通道已连通，标签绑定正常')
            return

        async def _run():
            try:
                _v1 = await self.browser.rebind_attached(account.platform, account.id)
                if not _v1:
                    self._feedback('重新绑定标签', '未找到平台标签：请在已有浏览器打开平台页面后重试', False)
                else:
                    self._feedback('重新绑定标签', '已重新绑定平台标签', True)
            except Exception as _v0:
                self._feedback('重新绑定标签', f'失败：{_v0}', False)
        self.browser.submit(_run())

    def switch_account_to_current_browser(self, account, *, open_url: bool=True, wait_bind_sec: float=0.0) -> dict:
        import subprocess
        import threading
        import time as _time
        import webbrowser
        from flow_studio.core import attach as attach_mod
        if account is None or not self._is_plugin_channel(account):
            return {'ok': False, 'reason': 'not_plugin_account'}
        bridge = getattr(self, 'extension_bridge', None)
        if bridge is None or not hasattr(bridge, 'authorize_account_rebind'):
            return {'ok': False, 'reason': 'bridge_unavailable'}
        key = f'{account.platform}/{account.id}'
        _v7 = self.pool.get(account.platform, account.id) or account
        if getattr(_v7, 'status', '') == 'busy' or str(getattr(_v7, 'busy_task_id', '') or '').strip():
            return {'ok': False, 'reason': 'account_busy', 'task_id': str(getattr(_v7, 'busy_task_id', '') or '')}
        old_owner = bridge.bound_instance_of(key) or str(getattr(account, 'plugin_instance_id', '') or '').strip()
        token_ttl = 120.0
        bind_tok = bridge.authorize_account_rebind(key, ttl_sec=token_ttl)
        self._pending_browser_switches()[key] = {'old_owner': old_owner, 'expires_at': _time.time() + token_ttl}
        _v8 = get_meta(account.platform)
        _v5 = str(self.config.get(f'platforms.{account.platform}.url', '') or '') or _v8.home_url
        _v1 = attach_mod.append_fs_account_param(_v5, key, bind_token=bind_tok)
        try:
            if callable(self.clipboard_setter):
                self.clipboard_setter(_v1)
            else:
                from PySide6.QtGui import QGuiApplication
                _v0 = QGuiApplication.instance()
                if _v0 is not None:
                    _v0.clipboard().setText(_v1)
        except Exception:
            _log.debug('写入换绑链接到剪贴板忽略异常', exc_info=True)
        _v6 = False
        _v10 = str(getattr(account, 'chrome_profile_dir', '') or '').strip()
        _v9 = bool(_v10)
        if open_url:
            if not _v10:
                _v2 = attach_mod.find_chrome_executable(str(self.config.get('browser.attach_chrome_path', '') or ''))
                if _v2:
                    try:
                        subprocess.Popen([_v2, _v1], close_fds=True)
                        _v6 = True
                    except Exception:
                        _v6 = False
                if not _v6:
                    try:
                        _v6 = bool(webbrowser.open(_v1, new=2))
                    except Exception:
                        _v6 = False
        if wait_bind_sec > 0:
            _v4 = _time.time() + float(wait_bind_sec)
            while _time.time() < _v4:
                _v3 = bridge.bound_instance_of(key)
                if _v3 and _v3 != old_owner:
                    return {'ok': True, 'token': bind_tok, 'url': _v1, 'launched': _v6, 'instance_id': _v3}
                _time.sleep(0.15)
        elif open_url:

            def _verify_async():
                _v0 = getattr(bridge, 'is_bind_token_consumed', None)
                _v2 = _time.time() + token_ttl
                while _time.time() < _v2:
                    _v1 = bridge.bound_instance_of(key)
                    if _v1 and _v1 != old_owner:
                        self._feedback('换到当前浏览器', f'账号 {key} 已成功迁移绑定至浏览器实例 {_v1}（原额度、分组与任务保留不变）', True)
                        return
                    if callable(_v0) and _v0(bind_tok):
                        self._feedback('换到当前浏览器', f'没有换绑：链接是在账号 {key} 原来的浏览器里打开的。如需更换，请重新操作并把链接粘贴到目标浏览器', False)
                        return
                    _time.sleep(0.25)
                self._pending_browser_switches().pop(key, None)
                self._feedback('换到当前浏览器', f"没有换绑：账号 {key} 仍绑定在 {old_owner or '（未绑定）'}，一次性链接已过期。请重新操作，并把链接粘贴到目标浏览器的地址栏打开（该浏览器需已安装配套插件）", False)
            threading.Thread(target=_verify_async, daemon=True, name='plugin-switch-browser').start()
        return {'ok': True, 'token': bind_tok, 'url': _v1, 'launched': _v6, 'needs_paste': _v9}

    def _auto_launch_attached_account(self, account) -> dict:
        from flow_studio.core import attach as attach_mod
        _v2 = str(getattr(account, 'chrome_user_data_dir', '') or '').strip()
        if not _v2 or attach_mod.is_default_chrome_user_data_dir(_v2):
            return {'ok': False, 'refused_default_profile': True, 'message': '系统默认 Chrome 配置档禁止开启 CDP 调试端口，请改用插件通道。'}
        _v1 = get_meta(account.platform)
        _v0 = str(self.config.get(f'platforms.{account.platform}.url', '') or '') or _v1.home_url
        return self.launch_attached_profile(int(account.cdp_port), _v2, str(getattr(account, 'chrome_profile_dir', '') or ''), url=_v0, attach_mode='cdp')

    def open_browser(self, account, visible: bool=True) -> None:
        title = '重连浏览器' if getattr(account, 'is_attached', False) else '启动浏览器'
        if getattr(account, 'is_attached', False) and getattr(account, 'attach_mode', 'plugin') == 'plugin':
            self._plugin_cmd_async(account, 'ping', title, '插件通道已连通：已打开已登录浏览器可直接复用')
            return

        async def _run():
            from flow_studio.core import attach as attach_mod
            if getattr(account, 'is_attached', False) and getattr(account, 'cdp_port', 0) > 0 and getattr(account, 'chrome_profile_dir', '') and (not attach_mod.probe_cdp(account.cdp_port, getattr(account, 'cdp_host', '127.0.0.1') or '127.0.0.1')):
                await asyncio.to_thread(self._auto_launch_attached_account, account)
            _v2 = await self.browser.open_session(account.platform, account.id)
            await self.browser.set_visible(_v2, visible)
            if not getattr(account, 'is_attached', False) and _v2.page is not None:
                _v0 = str(getattr(_v2.page, 'url', '') or '').strip()
                if not _v0 or _v0.lower().startswith('about:blank'):
                    _v1 = get_meta(account.platform)
                    _v3 = str(self.config.get(f'platforms.{account.platform}.url', '') or '') or _v1.home_url
                    try:
                        await _v2.page.goto(_v3, wait_until='domcontentloaded', timeout=45000)
                    except Exception:
                        _log.debug('内置浏览器打开主页导航忽略异常：%s', _v2.key, exc_info=True)
                await self.browser.probe_session_login(account.platform, account.id, emit_event=True)
        self.browser.submit(_run(), on_done=lambda err, _res: self._feedback(title, '已接入并置前' if err is None else f'接入失败：{err}\n若该配置档浏览器已在运行，CDP 端口不会监听（Chrome 136+ 默认目录忽略调试参数，这不是未登录）：请改插件通道，或关掉该窗口后由程序带独立目录启动（二选一）', err is None))

    def show_browser(self, account) -> None:
        if getattr(account, 'is_attached', False) and getattr(account, 'attach_mode', 'plugin') == 'plugin':
            self._plugin_cmd_async(account, 'focus_tab', '显示浏览器（置前）', '已把该浏览器标签置前')
            return
        self.open_browser(account, visible=True)

    def hide_browser(self, account) -> None:

        async def _run():
            _v0 = self.browser.sessions.get(f'{account.platform}/{account.id}')
            if _v0 is None or not _v0.context:
                raise RuntimeError('浏览器未连接，无可隐藏窗口（先启动/重连）')
            await self.browser.set_visible(_v0, False)
        self.browser.submit(_run(), on_done=lambda err, _res: self._feedback('隐藏浏览器', '已隐藏' if err is None else f'失败：{err}', err is None))

    def close_browser(self, account) -> None:
        title = '断开连接' if getattr(account, 'is_attached', False) else '关闭浏览器'
        self.browser.submit(self.browser.close_session(account.platform, account.id), on_done=lambda err, _res: self._feedback(title, '已断开（未关用户浏览器）' if err is None else f'失败：{err}', err is None))

    def open_browsers(self, accounts) -> int:
        accounts = list(accounts)
        for _v0 in accounts:
            self.open_browser(_v0, visible=True)
        return len(accounts)

    def remove_accounts(self, accounts, *, purge_local_data: bool=False) -> dict:
        import shutil
        _v3 = {'RUNNING', 'DOWNLOADED', 'SPLIT', 'QC_PENDING'}
        _v2 = {(_v18.platform, _v18.account_id) for _v18 in self.ledger.all() if _v18.state in _v3 and getattr(_v18, 'account_id', '')}
        _v14: list[str] = []
        _v16: list[str] = []
        _v15: set[str] = set()
        _v11 = self.dirs.profiles_dir.resolve()
        _v4 = (self.dirs.data_dir / 'attached_profiles').resolve()
        for _v8 in list(accounts or []):
            if _v8 is None:
                continue
            _v12 = str(getattr(_v8, 'platform', '') or '')
            _v1 = str(getattr(_v8, 'id', '') or '')
            if not _v12 or not _v1:
                continue
            _v9 = f'{_v12}/{_v1}'
            if _v9 in _v15:
                continue
            _v15.add(_v9)
            _v5 = self.pool.get(_v12, _v1)
            if _v5 is None:
                continue
            if _v5.status == 'busy' or (_v12, _v1) in _v2:
                _v16.append(_v9)
                continue
            try:
                if _v9 in getattr(self.browser, 'sessions', {}) or _v9 in getattr(self.browser, '_attach_states', {}):
                    self.browser.run_coro(self.browser.close_session(_v12, _v1), timeout=10)
            except Exception:
                _log.debug('删除账号时关闭浏览器会话忽略异常：%s', _v9, exc_info=True)
            getattr(self.browser, '_attach_states', {}).pop(_v9, None)
            getattr(self.browser, '_closed_keys', set()).discard(_v9)
            if self.extension_bridge is not None:
                _v6 = getattr(self.extension_bridge, 'forget_account', None)
                if callable(_v6):
                    try:
                        _v6(_v9)
                    except Exception:
                        _log.debug('清理插件账号缓存失败：%s', _v9, exc_info=True)
            for _v19 in self.ledger.all():
                if _v19.platform == _v12 and getattr(_v19, 'assigned_account_id', '') == _v1 and (_v19.state in ('PENDING', 'FAILED')):
                    self.ledger.try_mutate(_v19.id, lambda t: setattr(t, 'assigned_account_id', ''))
            _v21 = getattr(_v5, 'is_attached', False) and getattr(_v5, 'attach_mode', 'plugin') == 'plugin'
            with self.pool._lock:
                if not self.pool.remove(_v12, _v1):
                    continue
                _v14.append(_v9)
                if _v21:
                    _v13 = [_v0 for _v0 in self.pool.list(_v12) if getattr(_v0, 'is_attached', False) and getattr(_v0, 'attach_mode', 'plugin') == 'plugin']
                    if not _v13:
                        _v17 = getattr(self, '_manually_deleted_plugin_platforms', None)
                        if _v17 is None:
                            _v17 = set()
                            self._manually_deleted_plugin_platforms = _v17
                        _v17.add(_v12)
                        self.pool.set_plugin_auto_suppressed(_v12, True)
            if purge_local_data:
                if getattr(self.vault, 'unlocked', False):
                    try:
                        self.vault.delete_credential(_v9)
                    except Exception:
                        _log.debug('删除保险库凭据失败：%s', _v9, exc_info=True)
                try:
                    _v10 = (self.dirs.profiles_dir / _v12 / _v1).resolve()
                    if _v10 != _v11 and _v10.is_relative_to(_v11) and _v10.is_dir():
                        shutil.rmtree(_v10, ignore_errors=True)
                except OSError:
                    pass
                _v20 = str(getattr(_v5, 'chrome_user_data_dir', '') or '').strip()
                if _v20:
                    try:
                        _v7 = Path(_v20).resolve()
                        if _v7 != _v4 and _v7.is_relative_to(_v4) and _v7.is_dir():
                            shutil.rmtree(_v7, ignore_errors=True)
                    except OSError:
                        pass
        if _v14:
            self.log.info('已删除账号', f"共 {len(_v14)} 个：{', '.join(_v14)}" + ('（已清理本地凭据与缓存）' if purge_local_data else ''))
        return {'removed': _v14, 'skipped_busy': _v16, 'purged': bool(purge_local_data)}

    def login_accounts(self, accounts, mode: str='auto') -> int:
        accounts = list(accounts)
        for _v0 in accounts:
            if mode == 'manual':
                self.manual_login(_v0)
            else:
                self.auto_login(_v0)
        return len(accounts)

    def manual_login(self, account) -> None:
        if self._is_plugin_channel(account):
            self._plugin_cmd_async(account, 'focus_tab', '手动登录', '已把该平台标签置前，请在浏览器中完成登录；登录成功后插件会自动同步登录态')
            return

        async def _run():
            _v1 = get_meta(account.platform)
            _v4 = await self.browser.open_session(account.platform, account.id)
            await self.browser.set_visible(_v4, True)
            await _v4.page.goto(_v1.login_url, wait_until='domcontentloaded')
            for _ in range(300):
                await asyncio.sleep(2)
                if is_logged_in_url(_v4.page.url, _v1.hosts):
                    from flow_studio.platforms import create_adapter
                    _v0 = create_adapter(account.platform, self.config.get(f'platforms.{account.platform}.selectors', {}) or {})
                    if await _v0.check_login(_v4.page):
                        if hasattr(_v0, 'read_quota'):
                            _v2 = await _v0.read_quota(_v4.page)
                            if _v2:
                                self.pool.correct_quota(account, _v2)
                        else:
                            _v3 = await _v0.get_points(_v4.page, estimate=account.points)
                            if _v3.get('points') is not None and _v3.get('source') != 'ledger_estimate':
                                self.pool.correct_points(account, float(_v3['points']), source=str(_v3['source']))
                        self.pool.mark_idle(account, logged_in=True)
                        self.engine.resume_platform_scheduling(account.platform, account.id)
                        await self.browser.set_visible(_v4, False)
                        self.log.info('手动登录成功', account=_v4.key)
                        return
            self.log.warn('手动登录超时', account=_v4.key)
        self.browser.submit(_run())

    def auto_login(self, account) -> None:
        if getattr(account, 'is_attached', False):
            self.log.info('复用浏览器账号自动登录受限，转手动登录（复用已有会话）', account=account.id)
            self.manual_login(account)
            return
        if not self.vault.unlocked:
            self.log.warn('保险库未解锁，无法自动登录', account=account.id)
            return
        cred = self.vault.get_credential(f'{account.platform}/{account.id}')
        if not cred:
            self.log.warn('该账号无保存凭据，转手动登录', account=account.id)
            self.manual_login(account)
            return

        async def _run():
            _v3 = get_meta(account.platform)
            _v6 = await self.browser.open_session(account.platform, account.id)
            _v4 = _v6.page
            await _v4.goto(_v3.login_url, wait_until='domcontentloaded')
            _v5 = False
            for _ in range(60):
                await asyncio.sleep(1.5)
                _v7 = await self._snapshot(_v4)
                _v0 = decide_login_action(_v7, cred.get('email', ''), bool(cred.get('password')), bool(cred.get('totp_secret')), _v5)
                self.log.info(f'自动登录步骤 {_v0}', account=_v6.key)
                if _v0 == 'fill_email':
                    await _v4.locator("input[type='email']").first.fill(cred['email'])
                    await _v4.keyboard.press('Enter')
                elif _v0 == 'fill_password':
                    await _v4.locator("input[type='password']").first.fill(cred['password'])
                    await _v4.keyboard.press('Enter')
                    _v5 = True
                elif _v0 == 'fill_totp':
                    _v2 = totp(cred['totp_secret'])
                    await _v4.locator("input[name='totpPin'], #totpPin, input[autocomplete='one-time-code']").first.fill(_v2)
                    await _v4.keyboard.press('Enter')
                elif _v0 == 'pick_account':
                    await _v4.get_by_text(cred['email']).first.click()
                elif _v0 == 'manual_captcha':
                    await self.browser.set_visible(_v6, True)
                    self.log.warn('出现验证码，已弹出窗口请手动完成', account=_v6.key)
                    return self.manual_login(account)
                elif _v0 == 'wrong_password':
                    self.pool.mark_unusable(account, '密码不正确，待核对')
                    return
                elif _v0 in ('unusable_phone', 'unusable_no_2fa'):
                    self.pool.mark_unusable(account, '需要手机安全码' if _v0 == 'unusable_phone' else '需要二步验证但无 2FA 密钥')
                    return
                elif _v0 == 'rejected':
                    self.pool.mark_rate_limited(account, 'Google 拒绝登录')
                    return
                if is_logged_in_url(_v4.url, _v3.hosts):
                    from flow_studio.platforms import create_adapter
                    _v1 = create_adapter(account.platform, self.config.get(f'platforms.{account.platform}.selectors', {}) or {})
                    if await _v1.check_login(_v4):
                        _v6.last_url = str(_v4.url or '')
                        _v6.last_logged_in = True
                        self.pool.mark_idle(account, logged_in=True)
                        self.engine.resume_platform_scheduling(account.platform, account.id)
                        await self.browser.set_visible(_v6, False)
                        self.log.info('自动登录成功', account=_v6.key)
                        return
            self.log.warn('自动登录超时转手动', account=_v6.key)
            self.manual_login(account)
        self.browser.submit(_run())

    @staticmethod
    async def _snapshot(page) -> PageSnapshot:

        async def count(sel: str) -> int:
            try:
                return await page.locator(sel).count()
            except Exception:
                _log.debug('可预期异常回退默认值（count）', exc_info=True)
                return 0
        _v3 = ''
        try:
            _v3 = await page.inner_text('body', timeout=3000)
        except Exception:
            _log.debug('可预期异常已忽略（_snapshot）', exc_info=True)
        _v0 = []
        try:
            _v2 = await page.locator('text=/@/').all_inner_texts()
            _v0 = [_v1.strip() for _v1 in _v2 if '@' in _v1][:10]
        except Exception:
            _log.debug('可预期异常已忽略（_snapshot）', exc_info=True)
        return PageSnapshot(url=page.url, text=_v3[:4000], has_email_input=await count("input[type='email']") > 0, has_password_input=await count("input[type='password']") > 0, has_totp_input=await count("input[name='totpPin'], #totpPin") > 0, has_captcha=await count("iframe[src*='recaptcha'], .g-recaptcha") > 0, account_choices=_v0 if 'accountchooser' in page.url else [])

    def shutdown(self) -> None:

        def _step(name, fn):
            try:
                fn()
            except Exception:
                _log.exception('停机步骤失败（继续清理）：%s', name)
        if getattr(self, 'extension_bridge', None) is not None:
            _step('extension_bridge.shutdown', self.extension_bridge.shutdown)
        if hasattr(self.engine, 'begin_stop'):
            _step('engine.begin_stop', self.engine.begin_stop)
        if self.api:
            _step('api.stop', self.api.stop)
        _step('stop_mcp', self.stop_mcp)
        _step('browser.stop', self.browser.stop)
        _step('engine.shutdown', lambda: self.engine.shutdown(wait=True, timeout=3.0))

        def _transcribe_shutdown():
            from flow_studio.services.transcriber import begin_transcribe_shutdown
            begin_transcribe_shutdown()
        _step('transcribe_shutdown', _transcribe_shutdown)
        _step('kill_all', SubprocessJob.kill_all)

        def _bg():
            from flow_studio.ui.ui_brain_quota import shutdown_quota_workers
            from flow_studio.ui.ui_widgets import shutdown_background_calls
            shutdown_quota_workers(timeout_ms=1500)
            _v0 = shutdown_background_calls(timeout_ms=2000)
            if _v0:
                _log.warning('仍有 %d 个后台调用未退，保留持有随进程退出', _v0)
        _step('background_calls', _bg)
        _step('ledger.flush', self.ledger.flush)
        _step('transfers.close', self.transfers.close)
        _step('upload_db.close', self.upload_db.close)
        _step('db.close', self.db.close)

def instance_blocked_message() -> str:
    return 'AFS 的 MCP stdio 实例正在后台运行，GUI 无法同时启动（双引擎会重复扣点）。\n\n请先停止 stdio 子进程（关闭拉起它的 MCP 客户端或结束其进程），再启动 GUI；或继续通过该 stdio 接口操作。'

def _format_bridge_host(raw_host) -> str:
    import ipaddress
    _v2 = str(raw_host or '').strip()
    if _v2.startswith('[') and _v2.endswith(']'):
        _v0 = _v2[1:-1].strip()
    else:
        _v0 = _v2
    if not _v0 or _v0 == '0.0.0.0':
        return '127.0.0.1'
    if _v0 in ('::', '::1'):
        return '[::1]'
    try:
        _v1 = ipaddress.ip_address(_v0)
        if _v1.version == 4:
            return '127.0.0.1' if _v1.is_unspecified else str(_v1)
        return '[::1]' if _v1.is_unspecified or _v1.is_loopback else f'[{_v1}]'
    except ValueError:
        pass
    if ':' in _v0:
        return f'[{_v0}]'
    return _v0

def _bridge_to_running_gui(root) -> int:
    import tomllib
    from flow_studio.services.mcp_stdio_bridge import BridgeHttpError, BridgeUnavailable, run_bridge
    _v0 = AppDirs(root)
    _v4 = {}
    try:
        with open(_v0.config_path, 'rb') as _v2:
            _v4 = tomllib.load(_v2).get('mcp') or {}
    except (OSError, ValueError):
        _v4 = {}
    try:
        _v5 = int(_v4.get('port') or 8766)
    except (TypeError, ValueError):
        _v5 = 8766
    _v3 = _format_bridge_host(_v4.get('host'))
    _v6 = f'http://{_v3}:{_v5}/mcp'
    try:
        return run_bridge(sys.stdin, sys.stdout, _v6, token=str(_v4.get('token') or ''))
    except (BridgeUnavailable, BridgeHttpError) as _v1:
        try:
            from flow_studio.ui.ui_interaction import notify_running_instance
            notify_running_instance(b'mcp_stdio_blocked')
        except Exception:
            _log.debug('通知 GUI 弹窗失败', exc_info=True)
        print(f'AFS GUI 已在运行，--mcp-stdio 桥接其 HTTP MCP 失败：{_v1}。请在 GUI「输出与接口」页启用 MCP 接口（HTTP 传输）后重试，或关闭 GUI 后再以 stdio 独占模式启动。', file=sys.stderr)
        return 2

def _prepare_stdio_streams() -> bool:
    import os as _os
    if sys.stderr is None:
        try:
            sys.stderr = open(_os.devnull, 'w', encoding='utf-8')
        except OSError:
            pass
    for _v1 in (sys.stdin, sys.stdout, sys.stderr):
        _v0 = getattr(_v1, 'reconfigure', None)
        if callable(_v0):
            try:
                _v0(encoding='utf-8', errors='replace')
            except Exception:
                pass
    return sys.stdin is not None and sys.stdout is not None and hasattr(sys.stdin, 'readline') and hasattr(sys.stdout, 'write')

def run_install_mcp_clients(root: str | Path | None=None) -> int:
    import tomllib
    from flow_studio.services.mcp_onboarding import install_mcp_for_client
    _prepare_stdio_streams()
    _v1 = AppDirs(root)
    _v4: dict = {}
    try:
        if _v1.config_path.is_file():
            with open(_v1.config_path, 'rb') as _v2:
                _v4 = tomllib.load(_v2).get('mcp') or {}
    except (OSError, ValueError):
        _v4 = {}
    _v3 = str(_v4.get('host') or '127.0.0.1')
    try:
        _v5 = int(_v4.get('port') or 8766)
    except (TypeError, ValueError):
        _v5 = 8766
    _v7 = str(_v4.get('token') or '')
    for _v0 in ('antigravity', 'cursor', 'claude_desktop'):
        _v6 = install_mcp_for_client(_v0, host=_v3, port=_v5, token=_v7, install_skill=True)
        if sys.stdout is not None:
            if _v6.get('ok'):
                print(f"[完成] {_v0} -> {_v6.get('config_path')}")
            else:
                print(f"[跳过] {_v0}: {_v6.get('error')}")
    return 0

def run_mcp_stdio(root: str | Path | None=None) -> int:
    if not _prepare_stdio_streams():
        return 2
    _v1 = InstanceLock(instance_lock_path(AppDirs(root).data_dir))
    if not _v1.try_acquire():
        return _bridge_to_running_gui(root)
    try:
        ctx = AppContext(root)
        from flow_studio.services.mcp_server import McpHandlers, McpService
        _v0 = McpHandlers(ctx, drive=(ctx.drive_users, ctx.make_uploader()), readonly=lambda: bool(ctx.config.get('mcp.readonly', False)))
        _v2 = McpService(_v0, transport='stdio', log=ctx.log)
        ctx.mcp_service = _v2
        ctx.log.info('MCP stdio 无头模式启动（大脑全自动，GUI 请勿同开）')
        try:
            _v2.server.run(transport='stdio')
        finally:
            ctx.shutdown()
        return 0
    finally:
        _v1.release()

def _cli_help_text() -> str:
    return f'{APP_NAME} {format_version()} — 本地多账号视觉生产与视频采集工作台\n\n用法：\n  python main.py [选项]\n\n命令行选项：\n  -h, --help         显示本帮助说明并退出（不启动图形界面）\n  -V, --version      显示当前程序版本号并退出（不启动图形界面）\n  --mcp-stdio        以无头 MCP stdio 模式启动（若 GUI 已运行则自动桥接）\n  --allow-multi      跳过单实例互斥锁，允许强制多开实例\n\n说明：\n  未指定上述无头选项时将正常启动桌面图形界面；\n  Qt 原生参数（如 -platform offscreen）将自动透传给图形框架。'

def _restore_main_window(win) -> None:
    if getattr(win, '_edge_hider', None) is not None:
        win._edge_hider.restore_from_hidden()
    elif getattr(win, '_edge_hide', None) is not None:
        win._edge_hide.restore_from_hidden()
    if win.isMinimized():
        win.showNormal()
    else:
        win.show()
    win.raise_()
    win.activateWindow()

def main() -> int:
    import os as _os
    _v1 = sys.argv[1:]
    if any((arg in ('--version', '-V') for arg in _v1)):
        if sys.stdout is not None:
            print(f'{APP_NAME} {APP_VERSION}')
        return 0
    if any((arg in ('--help', '-h') for arg in _v1)):
        if sys.stdout is not None:
            print(_cli_help_text())
        return 0
    if '--transcribe-worker' in _v1:
        from flow_studio.services.transcribe_worker import main as _tw_main
        return int(_tw_main() or 0)
    if '--install-mcp-clients' in _v1:
        return run_install_mcp_clients()
    if '--mcp-stdio' in _v1:
        return run_mcp_stdio()
    if sys.stdout is None:
        try:
            sys.stdout = open(_os.devnull, 'w', encoding='utf-8')
        except OSError:
            pass
    if sys.stderr is None:
        try:
            sys.stderr = open(_os.devnull, 'w', encoding='utf-8')
        except OSError:
            pass
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    from flow_studio.ui.mini_window import MiniWindow
    from flow_studio.ui.ui_mainwindow import MainWindow
    if sys.platform == 'win32':
        try:
            import ctypes
            from flow_studio.common.app_meta import APP_ID
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    _v0 = QApplication(sys.argv)
    _v0.setOrganizationName(ORG_NAME)
    _v0.setApplicationName(APP_NAME)
    _v0.setApplicationVersion(APP_VERSION)
    if sys.platform.startswith('linux'):
        _v0.setDesktopFileName('flow-studio-pro')
    from flow_studio.common.app_meta import app_icon
    _v0.setWindowIcon(app_icon())
    _v0.setQuitOnLastWindowClosed(False)
    from flow_studio.ui.ui_interaction import SingleInstance
    _v6 = SingleInstance(parent=_v0)
    if '--allow-multi' not in sys.argv and (not _v6.try_acquire()):
        return 0
    _v3 = None
    if '--allow-multi' not in sys.argv:
        _v3 = InstanceLock(instance_lock_path(AppDirs().data_dir))
        if not _v3.try_acquire():
            print(instance_blocked_message(), file=sys.stderr)
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(None, 'AFS 已在后台运行', instance_blocked_message())
            return 2
    ctx = AppContext()
    ctx.start_api()
    _v4 = False
    if ctx.config.get('mcp.enabled', False):
        if not ctx.start_mcp():
            _v4 = True
            ctx.config.set('mcp.enabled', False)
    window = MainWindow(ctx)
    if hasattr(window, 'output_panel') and hasattr(window.output_panel, 'sync_mcp_runtime_status'):
        window.output_panel.sync_mcp_runtime_status()

    def _open_main():
        _restore_main_window(window)
    _v5 = MiniWindow(ctx, on_open_main=_open_main)
    ctx.mini_window = _v5
    _v6.show_requested.connect(_open_main)

    def _on_mcp_stdio_blocked():
        _open_main()
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(window, '外部 MCP 客户端尝试连接', '有外部 MCP stdio 客户端尝试连接，但 GUI 的 MCP 接口未启用或不可达，已拒绝其连接。\n\n请在「输出与接口」页启用 MCP 接口（HTTP 传输）后让客户端重试；启用后 stdio 客户端会自动桥接到 GUI 的 MCP，无需关闭 GUI。')
    _v6.mcp_stdio_requested.connect(_on_mcp_stdio_blocked)
    window.begin_startup()
    if _v4 and _v0.platformName() != 'offscreen':
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QMessageBox

        def _warn_mcp_conflict() -> None:
            _v1, _v0 = ctx.format_mcp_error_dialog()
            QMessageBox.warning(window if window.isVisible() else None, _v1, _v0)
        QTimer.singleShot(350, _v0, _warn_mcp_conflict)
    _v2 = _v0.exec()
    ctx.shutdown()
    if _v3 is not None:
        _v3.release()
    return _v2
if __name__ == '__main__':
    raise SystemExit(main())
