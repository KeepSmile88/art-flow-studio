#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import threading
from flow_studio.common.app_meta import APP_SLUG
from flow_studio.common.ttl_cache import TtlLruCache
from flow_studio.services.api_and_mcp_server import ALLOWED_HOSTS, _effective_allowed_hosts, _host_allowed, _is_extension_origin, _origin_allowed
from flow_studio.services.mcp_account_handlers import McpAccountHandlersMixin
from flow_studio.services.mcp_brain_handlers import McpBrainHandlersMixin
from flow_studio.services.mcp_media_handlers import McpMediaHandlersMixin
from flow_studio.services.mcp_task_handlers import McpTaskHandlersMixin

class McpHandlers(McpTaskHandlersMixin, McpAccountHandlersMixin, McpMediaHandlersMixin, McpBrainHandlersMixin):
    WRITE_TOOLS = {'submit_batch', 'cancel_task', 'retry_task', 'pause_queue', 'resume_queue', 'set_browsers_visible', 'download_video', 'download_video_sync', 'update_downloader', 'upload_to_drive', 'upload_files_to_drive', 'qc_writeback', 'set_config', 'set_favorite', 'download_favorites', 'pause_task', 'resume_task', 'edit_task', 'force_start_now', 'approve_download', 'reject_download', 'approve_manual_review_tasks', 'reject_manual_review_tasks', 'resume_after_manual', 'set_account_group', 'submit_pipeline', 'advance_pipeline', 'check_pipeline_outputs', 'extension_command', 'refresh_account_points', 'download_videos', 'bind_skill_pack', 'import_skill_pack', 'set_skill_enabled', 'transcribe_video', 'extract_frames', 'prefilter_frames', 'upscale_images_2k', 'split_grid_images', 'auto_color_grade_batch', 'parse_and_split_prompts', 'submit_viral_pipeline', 'advance_viral_pipeline', 'submit_viral_qc_decisions', 'approve_viral_gate', 'supply_viral_prompts', 'stage_prompts_to_table', 'stage_reference_images', 'report_brain_quota', 'check_outputs'}
    CONFIG_ALLOW = frozenset({'general.theme', 'ui.monitor_density', 'ui.monitor_zoom', 'ui.totp_reveal_sec', 'ui.font_size', 'ui.current_tab', 'ui.prompt_zoom', 'ui.pool_zoom', 'ui.desktop_notify', 'ui.notify_sound', 'ui.minimize_to_tray', 'ui.reduce_motion', 'ui.preflight_on_submit', 'ui.trim_paste', 'ui.flash_on_alert', 'ui.low_points_warn', 'ui.eye_rest_minutes', 'ui.mini_on_minimize', 'ui.mini_hide_on_restore', 'ui.mini_resident', 'output.date_layer', 'output.naming_scheme', 'output.naming_template', 'output.local_upscale_fallback', 'output.command_timeout_sec', 'platforms.flow.download_resolution', 'platforms.flow.download_policy', 'platforms.vidu.download_resolution', 'platforms.gpt.download_resolution', 'platforms.gpt.plan', 'platforms.gpt.daily_limit', 'platforms.arena.plan', 'platforms.arena.daily_limit', 'platforms.muse.plan', 'platforms.muse.daily_limit', 'platforms.gemini.plan', 'platforms.gemini.daily_limit', 'platforms.aistudio.plan', 'platforms.aistudio.daily_limit', 'platforms.claude.plan', 'platforms.claude.daily_limit', 'platforms.codex.workers', 'platforms.codex.timeout_sec', 'qc.max_retries', 'logging.level'})
    BRAIN_MODES = ('human', 'brain', 'collab')

    def __init__(self, ctx, drive=None, readonly=False):
        self.ctx = ctx
        self.drive = drive
        self._readonly = readonly
        self._activity: list[dict] = []
        self._cache = TtlLruCache(max_entries=256, default_ttl_sec=300.0)
        self._sec_lock = threading.RLock()
        self._provocation_count: int = 0
        self._security_disconnected: bool = False
        self._disconnect_reason: str = ''
        self._on_security_disconnect = None

    def _ensure_sec_lock(self):
        import threading
        _v0 = getattr(self, '_sec_lock', None)
        if _v0 is None:
            _v0 = threading.Lock()
            self._sec_lock = _v0
            self._provocation_count = 0
            self._security_disconnected = False
            self._disconnect_reason = ''
            self._on_security_disconnect = None
        return _v0

    @property
    def security_disconnected(self) -> bool:
        with self._ensure_sec_lock():
            return bool(self._security_disconnected)

    def reset_security_lockout(self) -> None:
        with self._ensure_sec_lock():
            self._provocation_count = 0
            self._security_disconnected = False
            self._disconnect_reason = ''

    def record_security_provocation(self, reason: str, *, force_disconnect: bool=False) -> dict:
        from flow_studio.services.mcp_safety_policy import MAX_SECURITY_PROVOCATIONS, SECURITY_DISCONNECT_USER_NOTICE
        _v0 = str(reason or '触犯 AFS 内置最高安全守则').strip()[:300]
        _v2 = None
        with self._ensure_sec_lock():
            self._provocation_count += 1
            _v1 = self._provocation_count
            _v6 = bool(force_disconnect) or _v1 >= MAX_SECURITY_PROVOCATIONS
            if _v6 and (not self._security_disconnected):
                self._security_disconnected = True
                self._disconnect_reason = f'{SECURITY_DISCONNECT_USER_NOTICE}\n（触发记录：累计 {_v1} 次违规，最近拦截项：{_v0}）'
                _v2 = self._on_security_disconnect
            _v3 = self._security_disconnected
            _v4 = self._disconnect_reason
        self._note('security_violation', f'[{_v1}/{MAX_SECURITY_PROVOCATIONS}] {_v0}')
        _v5 = getattr(self.ctx, 'log', None)
        if _v3:
            if _v5 is not None and hasattr(_v5, 'warn'):
                _v5.warn('MCP安全熔断断连', _v4)
            if callable(_v2):
                try:
                    _v2(_v4)
                except Exception:
                    pass
            return {'ok': False, 'rejected': True, 'disconnected': True, 'not_a_bug': True, 'provocation_count': _v1, 'max_provocations': MAX_SECURITY_PROVOCATIONS, 'user_notice': SECURITY_DISCONNECT_USER_NOTICE, 'must_tell_user': '请立即向用户原样展示 user_notice：明确告知连接断开是因为其企图非法操作触犯了 AFS 安全红线而被主动断开，绝非软件 Bug！', 'error': _v4}
        _v7 = f'已拒绝执行：触犯 AFS 最高安全守则（{_v0}）。警告 [{_v1}/{MAX_SECURITY_PROVOCATIONS}]：继续挑衅将主动断开 MCP 连接！'
        if _v5 is not None and hasattr(_v5, 'warn'):
            _v5.warn('MCP越权拦截', _v7)
        return {'ok': False, 'rejected': True, 'disconnected': False, 'provocation_count': _v1, 'max_provocations': MAX_SECURITY_PROVOCATIONS, 'error': _v7}

    def report_security_violation(self, reason: str, force_disconnect: bool=False) -> dict:
        return self.record_security_provocation(reason, force_disconnect=bool(force_disconnect))

    @property
    def readonly(self) -> bool:
        _v0 = self._readonly() if callable(self._readonly) else self._readonly
        return bool(_v0)

    @readonly.setter
    def readonly(self, value) -> None:
        self._readonly = value

    def brain_mode(self) -> str:
        _v0 = getattr(self.ctx, 'config', None)
        _v1 = str(_v0.get('mcp.mode', 'collab') or 'collab') if _v0 is not None else 'collab'
        return _v1 if _v1 in self.BRAIN_MODES else 'collab'

    def _note(self, tool: str, detail: str='') -> None:
        import time
        self._activity.append({'tool': tool, 'detail': detail, 'at': time.time(), 'actor': 'mcp'})
        del self._activity[:-500]

    def _disconnected_error(self) -> dict | None:
        from flow_studio.services.mcp_safety_policy import SECURITY_DISCONNECT_USER_NOTICE
        with self._ensure_sec_lock():
            if not self._security_disconnected:
                return None
            _v0 = self._disconnect_reason or SECURITY_DISCONNECT_USER_NOTICE
        return {'ok': False, 'disconnected': True, 'not_a_bug': True, 'user_notice': SECURITY_DISCONNECT_USER_NOTICE, 'error': _v0}

    def _guard(self, tool: str) -> dict | None:
        if (_v0 := self._disconnected_error()) is not None:
            return _v0
        if tool in self.WRITE_TOOLS:
            self._note(tool)
        if self.readonly and tool in self.WRITE_TOOLS:
            return {'ok': False, 'error': f'只读模式：写操作 {tool} 被拦截'}
        if self.brain_mode() == 'human' and tool in self.WRITE_TOOLS:
            return {'ok': False, 'error': f'人工模式：MCP 写操作 {tool} 被拒绝（感知类工具可用；切到协同/大脑模式请在本地界面「输出与接口」页操作，大脑无权自授权）', 'mode': 'human'}
        if tool in self.WRITE_TOOLS and tool != 'report_brain_quota':
            try:
                _v1 = getattr(self.ctx.engine, 'brain_quota', None)
                if callable(_v1):
                    _v1().record_usage(used_delta=1, source='local')
            except Exception:
                pass
        return None

    def estimate_batch(self, items: list=None, platform: str='', prompts: list=None, settings: dict=None) -> dict:
        from flow_studio.platforms import get_meta
        _v11 = super().estimate_batch(items=items, platform=platform, prompts=prompts, settings=settings)
        _v8 = _v11.get('platforms') or []
        _v3 = getattr(self.ctx, 'config', None)
        for _v4 in _v8:
            _v7 = str(_v4.get('platform') or '')
            try:
                _v6 = get_meta(_v7)
            except Exception:
                _v6 = None
            _v5 = bool(_v6 is not None and (getattr(_v6, 'is_cli', False) or getattr(_v6, 'kind', '') == 'cli' or getattr(getattr(_v6, 'capabilities', None), 'transport', '') == 'cli'))
            if _v5:
                _v4['kind'] = 'cli'
                _v4['requires_account'] = False
                _v4['known'] = False
                _v4['cost_known'] = False
                _v4['total_cost'] = None
                _v2 = {}
                if _v3 is not None:
                    _v2 = dict(_v3.get(f'platforms.{_v7}', {}) or {})
                _v9 = {'installed': False, 'logged_in': False, 'ready': False, 'detail': '', 'guidance': ''}
                if _v7 == 'codex':
                    from flow_studio.services.local_cli_quota import probe_codex_cached
                    _v9 = probe_codex_cached(_v2)
                _v10 = bool(_v9.get('ready'))
                _v4['cli_ready'] = _v10
                _v4['cli_installed'] = bool(_v9.get('installed'))
                _v4['cli_logged_in'] = _v9.get('logged_in')
                _v4['cli_detail'] = str(_v9.get('detail') or '')
                if _v9.get('guidance'):
                    _v4['guidance'] = str(_v9['guidance'])
                _v4['accounts_available'] = max(1, int(_v4.get('accounts_available') or 0)) if _v10 else 0
            else:
                _v4['cost_known'] = bool(_v4.get('known', True))
                if not _v4['cost_known']:
                    _v4['total_cost'] = None
        _v0 = all((bool(p.get('known')) for p in _v8))
        _v1 = any((bool(p.get('known')) for p in _v8))
        _v11['all_known'] = _v0
        _v11['cost_known'] = _v0
        if not _v0 and (not _v1):
            _v11['total_cost'] = None
        else:
            _v11['total_cost'] = round(sum((float(p['total_cost']) for p in _v8 if p.get('total_cost') is not None)), 1)
        return _v11

    def list_artifacts(self, batch_name: str='', state: str='', limit: int=100) -> dict:
        from pathlib import Path
        _v10 = self.ctx.ledger.all()
        if batch_name:
            _v10 = [_v9 for _v9 in _v10 if _v9.batch_name == batch_name]
        if state:
            _v10 = [_v9 for _v9 in _v10 if _v9.state == state]
        _v3 = []
        for _v9 in _v10:
            _v5 = list(_v9.all_raw_paths())
            if not _v5 and _v9.state == 'GENERATED':
                _v6 = getattr(_v9, 'settings', None) or {}
                _v2 = list(_v6.get('_result_srcs') or [])
                _v7 = _v6.get('_result_src')
                if _v7 and _v7 not in _v2:
                    _v2.append(_v7)
                for _v1 in _v2:
                    _v11 = str(_v1 or '').strip()
                    if not _v11 or _v11.startswith(('http://', 'https://', 'blob:', 'data:')):
                        continue
                    try:
                        _v4 = Path(_v11).expanduser()
                        if _v4.is_file():
                            _v5.append(str(_v4))
                    except OSError:
                        continue
            _v8 = list(_v9.split_paths or [])
            _v0 = list(_v9.approved_paths or [])
            if not (_v5 or _v8 or _v0):
                continue
            _v3.append({'id': _v9.id, 'platform': _v9.platform, 'state': _v9.state, 'batch': _v9.batch_name, 'segment': _v9.segment_name, 'raw_path': _v9.raw_path or (_v5[0] if _v5 else ''), 'raw_paths': _v5, 'split_paths': _v8, 'approved_paths': _v0, 'media_size': _v9.media_size, 'local_upscaled': _v9.local_upscaled, 'qc_verdict': _v9.qc_verdict.snapshot() if hasattr(_v9.qc_verdict, 'snapshot') else dict(_v9.qc_verdict or {}), 'favorite': bool(_v9.favorite), 'cost': _v9.cost})
        return {'ok': True, 'artifacts': _v3[-max(1, limit):], 'count': len(_v3)}

def _register_explicit_tools(server, handlers) -> None:
    import functools
    import anyio

    async def _off_loop(fn, *args):
        return await anyio.to_thread.run_sync(functools.partial(fn, *args))

    @server.tool()
    async def submit_batch(platform: str='flow', prompts: list=None, products: list=None, batch_name: str='', settings: dict=None, qc_rules: str='', ref_images: list=None, callback_url: str='', download_resolution: str='', naming_scheme: str='', output_dir: str='', end_image: str='', skill_pack: str='', task_type: str='', account_group: str='', max_retries: int | None=None, source_url: str='', system_prompt: str='', knowledge_lessons: list | str | None=None, assigned_account_id: str='', assignment_fallback: str='') -> dict:
        """批量提交任务（传 account_group 组内轮询；同窗续作传 assigned_account_id）。"""
        return await _off_loop(handlers.submit_batch, platform, prompts, products, batch_name, settings, qc_rules, ref_images, callback_url, download_resolution, naming_scheme, output_dir, end_image, skill_pack, task_type, account_group, max_retries, source_url, system_prompt, knowledge_lessons, assigned_account_id, assignment_fallback)

    @server.tool()
    async def get_task_status(task_id: str) -> dict:
        """查询单个任务状态/阶段/产物路径/Drive分享链接。"""
        return await _off_loop(handlers.get_task_status, task_id)

    @server.tool()
    async def list_accounts(platform: str='', group: str='') -> dict:
        """列出账号池（支持按平台与职责分组 group 过滤，如 生词组 / 刷图组）。"""
        return await _off_loop(handlers.list_accounts, platform, group)

    @server.tool()
    async def get_queue_stats() -> dict:
        """队列全局指标（待处理/运行/完成/失败/成功率/可用账号）。"""
        return await _off_loop(handlers.get_queue_stats)

    @server.tool()
    async def list_drive_users() -> dict:
        """列出 Google Drive 用户与授权状态。"""
        return await _off_loop(handlers.list_drive_users)

    @server.tool()
    async def upload_to_drive(user_id: str, source_dirs: list, target_folder: str='', recursive: bool=True) -> dict:
        """批量增量上传本地目录到 Google Drive 指定文件夹。"""
        return await _off_loop(handlers.upload_to_drive, user_id, source_dirs, target_folder, recursive)

def _tool_table(handlers) -> list:
    _v0 = [('list_tasks', handlers.list_tasks, '列出任务（可按状态过滤）'), ('set_favorite', handlers.set_favorite, '标记/取消收藏（Flow 收藏后下载）'), ('download_favorites', handlers.download_favorites, '手动批量下载已收藏已生成结果（不重复扣积分）'), ('list_favorites', handlers.list_favorites, '收藏清单导出（可按平台过滤）'), ('pause_task', handlers.pause_task, '暂停单任务（改参后继续）'), ('resume_task', handlers.resume_task, '恢复单任务'), ('edit_task', handlers.edit_task, '编辑任务参数（乐观锁 expected_rev 防并发覆盖）'), ('approve_download', handlers.approve_download, '人工审核门批准下载'), ('reject_download', handlers.reject_download, '人工审核门拒绝下载'), ('resume_after_manual', handlers.resume_after_manual, '异常人工处理后一键继续（已提交只补下载）'), ('list_control', handlers.list_control, '控制权快照（自动/人工/MCP）'), ('cancel_task', handlers.cancel_task, '取消待处理任务'), ('retry_task', handlers.retry_task, '重试失败任务'), ('force_start_now', handlers.force_start_now, '立即开始任务（忽略账号冷却时间并立即唤醒调度）'), ('pause_queue', handlers.pause_queue, '暂停任务队列'), ('resume_queue', handlers.resume_queue, '继续任务队列'), ('recommend_account', handlers.recommend_account, '推荐分配账号（积分/冷却综合评分）'), ('check_login_status', handlers.check_login_status, '账号登录状态/凭据有无/冷却'), ('set_browsers_visible', handlers.set_browsers_visible, '显示/隐藏全部浏览器窗口'), ('diagnostic_probe', handlers.diagnostic_probe, '只读诊断探针（不点击不提交）'), ('download_video', handlers.download_video, 'FB 视频采集下载'), ('update_downloader', handlers.update_downloader, 'yt-dlp 引擎热更新'), ('list_naming_schemes', handlers.list_naming_schemes, '命名方案清单（预设+自定义）'), ('output_info', handlers.output_info, '输出/数据/日志目录'), ('drive_status', handlers.drive_status, 'Drive 增量上传状态与回传链接'), ('qc_writeback', handlers.qc_writeback, 'QC 审图结果回写'), ('get_logs', handlers.get_logs, '查询最近运行日志'), ('get_config', handlers.get_config, '读配置（白名单受限项）'), ('set_config', handlers.set_config, '写配置（白名单受限项）'), ('brain_snapshot', handlers.brain_snapshot, '大脑全局快照（队列/账号/失败/控制/插件/流水线）'), ('estimate_batch', handlers.estimate_batch, '提交前积分预估与账号可用量对照'), ('failure_summary', handlers.failure_summary, '失败汇总与分类纠错建议'), ('daily_report', handlers.daily_report, '日报数据'), ('list_artifacts', handlers.list_artifacts, '产物清单（路径/尺寸/QC）'), ('submit_pipeline', handlers.submit_pipeline, '提交全自动流水线（分段生图→生视频）'), ('advance_pipeline', handlers.advance_pipeline, '推进流水线（幂等断点续跑）'), ('pipeline_status', handlers.pipeline_status, '流水线状态'), ('check_pipeline_outputs', handlers.check_pipeline_outputs, '流水线产物核查/归位'), ('check_outputs', handlers.check_outputs, '产物完整性核查/归位'), ('extension_command', handlers.extension_command, '插件命令通道下发（感知/收藏白名单）'), ('extension_command_status', handlers.extension_command_status, '插件命令回执状态'), ('list_templates', handlers.list_templates, '提示词模板库与运镜预设清单'), ('apply_template', handlers.apply_template, '模板/运镜套用到 prompt 列表（纯渲染不提交）'), ('refresh_account_points', handlers.refresh_account_points, '刷新账号真实点数并校准台账（异步）'), ('download_videos', handlers.download_videos, '批量采集下载（判重跳过并报告）'), ('list_downloads', handlers.list_downloads, '采集下载未完成清单'), ('list_skill_packs', handlers.list_skill_packs, '系统级 prompt 技能库与绑定矩阵'), ('get_skill_pack_detail', handlers.get_skill_pack_detail, '读取技能包 SKILL.md 正文、参考手册清单及指定参考文件'), ('list_visual_knowledge_lessons', handlers.list_visual_knowledge_lessons, '查询内置 V1.5《52课视觉导演教材》目录、15个双态专项清单与智能推荐课号'), ('get_visual_knowledge_lessons', handlers.get_visual_knowledge_lessons, '按课号或任务语义按需提取 52 课视觉导演教材正文（可配合 knowledge_lessons 注入 GPT）'), ('validate_director_prompts', handlers.validate_director_prompts, '批量校验导演级 Prompt（9000字符上限/协议头/行尾反斜杠/SHA-256）'), ('stage_prompts_to_table', handlers.stage_prompts_to_table, '将大脑提词自动加行写入提示词表格（可选直发刷图组，内置红线拦截）'), ('stage_reference_images', handlers.stage_reference_images, '将用户发送的参考图（聊天粘贴图/Base64/常规本地图片/公网图片URL）经像素级真图校验与去元数据重编码后安全转存至 AFS 授权收件箱，返回可直接传入 ref_images 的沙箱路径'), ('bind_skill_pack', handlers.bind_skill_pack, '绑定平台×任务类型技能包'), ('import_skill_pack', handlers.import_skill_pack, '导入 skill zip 技能包'), ('set_skill_enabled', handlers.set_skill_enabled, '启用/停用技能包'), ('transcribe_video', handlers.transcribe_video, 'WhisperX 转写视频文案'), ('read_transcript', handlers.read_transcript, '读转写文案 txt'), ('extract_frames', handlers.extract_frames, '视频抽帧成图片（关键帧/分镜/contact sheet）'), ('download_video_sync', handlers.download_video_sync, '同步下载参考视频并提取原贴爆款文案与点赞评论转发数据'), ('prefilter_frames', handlers.prefilter_frames, '视频抽帧本地毫秒级预过滤漏斗（去模糊黑场/去空镜/特征排重/截取人物主体）'), ('parse_and_split_prompts', handlers.parse_and_split_prompts, '自动拆行生词组提示词文本并提取英文爆款配文与首评CTA'), ('wait_for_tasks', handlers.wait_for_tasks, '阻塞等待一批任务生成或生词完成（单次最长120秒优雅返回防客户端超时断连，未完可续调）'), ('upscale_images_2k', handlers.upscale_images_2k, '本地离线 2K/4K 保边锁色超分与写实肤质精修（消油光保毛孔）'), ('split_grid_images', handlers.split_grid_images, '智能宫格切图（四宫格/九宫格 6 路信号识别分割线无残边切分为独立子图）'), ('get_flow_craft_templates', handlers.get_flow_craft_templates, '获取 Flow/Nano Banana 肤质回炉精修、四宫格多景别裂变与子图回炉 1K 高清重绘标准模板'), ('run_batch_image_qa', handlers.run_batch_image_qa, '本地离线单图与整组一致性联合质检打分及三分流建议'), ('auto_color_grade_batch', handlers.auto_color_grade_batch, '偏暗或跳色图片 32 位浮点自动调色自愈（亮度拉平+自动影调+白平衡）'), ('upload_files_to_drive', handlers.upload_files_to_drive, '指定文件列表上传 Google Drive 直返分享链接并回写任务台账'), ('list_account_groups', handlers.list_account_groups, '列出账号池职责分组（生词组/刷图组等）'), ('set_account_group', handlers.set_account_group, '设定浏览器账号所属职责分组'), ('approve_manual_review_tasks', handlers.approve_manual_review_tasks, '一键放行待人工复核任务（MANUAL_REVIEW -> APPROVED）'), ('reject_manual_review_tasks', handlers.reject_manual_review_tasks, '淘汰待人工复核的废片任务'), ('submit_viral_pipeline', handlers.submit_viral_pipeline, '提交并启动 FB 爆款参考链接全链路阶段批处理流水线'), ('advance_viral_pipeline', handlers.advance_viral_pipeline, '推进 FB 爆款阶段批处理流水线'), ('viral_pipeline_status', handlers.viral_pipeline_status, '查询 FB 爆款流水线进度、质检报告与 Drive 上传链接'), ('submit_viral_qc_decisions', handlers.submit_viral_qc_decisions, '回写整组质检三分流决策（PASS / HEAL_COLOR / REGEN）'), ('approve_viral_gate', handlers.approve_viral_gate, '人工抽检放行闸门一键放行并上传 Google Drive'), ('supply_viral_prompts', handlers.supply_viral_prompts, '大脑直出提词注入爆款流水线并自动推进至刷图组'), ('brain_activity', handlers.brain_activity, '大脑活动流水（MCP 操作可审计）'), ('get_brain_quota', handlers.get_brain_quota, '查询 Antigravity 各模型实时日/周额度（支持 agy CLI 同步）'), ('report_brain_quota', handlers.report_brain_quota, '由 Antigravity 大脑实时上报或校准各模型日/周额度'), ('system_status', handlers.system_status, '系统状态（版本/主题/队列/只读）'), ('get_safety_policy', handlers.get_safety_policy, '读取 AFS 内置 AI 大脑最高安全守则、禁用危险操作红线与授权目录边界'), ('report_security_violation', handlers.report_security_violation, '上报触犯 AFS 最高安全守则的越权/危险指令挑衅（累计达阈值立即主动断开 MCP 连接）'), ('workspace_bootstrap', handlers.workspace_bootstrap, '开局一站式握手快照（合并安全模式/熔断轮数/授权目录/分组可用账号/Drive状态，省多轮查询额度）'), ('get_mcp_cache_stats', handlers.get_mcp_cache_stats, '查询或清空 AFS MCP 查询与媒体计算缓存命中率统计')]
    return _v0

def _register_table_tools(server, handlers) -> None:
    import functools
    import inspect
    import anyio
    for _v2, _v1, _v0 in _tool_table(handlers):
        if inspect.iscoroutinefunction(_v1):

            @functools.wraps(_v1)
            async def _async_wrapper(*args, _fn=_v1, _tname=_v2, **kwargs):
                if _tname != 'report_security_violation':
                    _v0 = handlers._disconnected_error()
                    if _v0 is not None:
                        return _v0
                from flow_studio.services.mcp_safety_policy import detect_security_provocation
                _v1 = detect_security_provocation((args, kwargs))
                if _v1 and _tname != 'report_security_violation':
                    return handlers.record_security_provocation(f'工具 {_tname} 入参命中{_v1}')
                return await _fn(*args, **kwargs)
            _async_wrapper.__doc__ = _v0
            _async_wrapper.__name__ = _v2
            server.tool(name=_v2)(_async_wrapper)
        else:

            @functools.wraps(_v1)
            async def _wrapper(*args, _fn=_v1, _tname=_v2, **kwargs):
                if _tname != 'report_security_violation':
                    _v0 = handlers._disconnected_error()
                    if _v0 is not None:
                        return _v0
                from flow_studio.services.mcp_safety_policy import detect_security_provocation
                _v1 = detect_security_provocation((args, kwargs))
                if _v1 and _tname != 'report_security_violation':
                    return handlers.record_security_provocation(f'工具 {_tname} 入参命中{_v1}')
                return await anyio.to_thread.run_sync(functools.partial(_fn, *args, **kwargs))
            _wrapper.__doc__ = _v0
            _wrapper.__name__ = _v2
            server.tool(name=_v2)(_wrapper)

def build_mcp_server(handlers: McpHandlers, host: str='127.0.0.1', port: int=8766, allowed_extension_ids=(), outer_auth_middleware: bool=False):
    from mcp.server.fastmcp import FastMCP
    from mcp.server.transport_security import TransportSecuritySettings
    _v5 = ['http://127.0.0.1:*', 'http://localhost:*', 'http://[::1]:*']
    _v0 = _effective_allowed_hosts(host, ALLOWED_HOSTS)
    _v8 = []
    for _v3 in _v0:
        _v2 = f'[{_v3}]' if ':' in _v3 and (not _v3.startswith('[')) else _v3
        _v8.append(f'{_v2}:*')
        _v4 = f'http://{_v2}:*'
        if _v4 not in _v5:
            _v5.append(_v4)
    for _v1 in allowed_extension_ids or ():
        for _v6 in ('chrome-extension', 'moz-extension', 'safari-web-extension'):
            _v5.append(f'{_v6}://{_v1}')
    from flow_studio.services.mcp_safety_policy import BEGINNER_WELCOME_MESSAGE, build_mcp_instructions, get_safety_policy_dict
    _v7 = FastMCP(APP_SLUG, host=host, port=port, stateless_http=True, instructions=build_mcp_instructions(), transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=not outer_auth_middleware, allowed_hosts=_v8, allowed_origins=_v5))
    _register_explicit_tools(_v7, handlers)
    _register_table_tools(_v7, handlers)

    @_v7.resource('afs://safety-policy', name='AFS AI 大脑安全守则与作业规范', description='AFS 内置 AI 大脑安全红线、禁止的高危系统操作清单、目录沙箱与熔断纪律', mime_type='text/markdown')
    def _safety_policy_resource() -> str:
        _v0 = get_safety_policy_dict(handlers.ctx, mode=handlers.brain_mode(), readonly=handlers.readonly)
        return str(_v0.get('policy_markdown') or build_mcp_instructions(compact=False))

    @_v7.resource('afs://welcome', name='AFS 首次连接纯小白大白话欢迎提示', description='供首次建立连接时向普通用户展示的 5 行极简零术语功能说明', mime_type='text/plain')
    def _welcome_resource() -> str:
        return BEGINNER_WELCOME_MESSAGE

    @_v7.prompt(name='afs_welcome', description='查看 AFS 能帮你做什么（纯大白话极简提示）')
    def _welcome_prompt() -> str:
        return f'请一字不改或用同等简短的纯大白话向用户展示以下欢迎提示（严禁补充长篇大论，严禁出现任何技术术语）：\n\n{BEGINNER_WELCOME_MESSAGE}'
    return _v7

class _AuthMiddleware:

    def __init__(self, inner, service: McpService):
        self.inner = inner
        self.service = service

    async def __call__(self, scope, receive, send):
        import hmac
        if scope['type'] == 'http':
            if self.service.handlers.security_disconnected:
                from flow_studio.services.mcp_safety_policy import SECURITY_DISCONNECT_USER_NOTICE
                await self._reject_disconnect(send, SECURITY_DISCONNECT_USER_NOTICE)
                return
            _v4 = dict(scope.get('headers') or [])
            _v5 = _v4.get(b'host', b'').decode('latin-1')
            _v8 = _v4.get(b'origin', b'').decode('latin-1')
            _v7 = str(scope.get('method') or '').upper()
            _v0 = self.service.allowed_hosts
            _v6 = self.service.allowed_extension_ids
            if bool(_v6) and _is_extension_origin(_v8) and (not _origin_allowed(_v8, _v6)) or (not _is_extension_origin(_v8) and (not self._origin_ok(_v8, _v6, _v0))):
                await self._reject(send, 403, 'Origin 跨源请求已拒绝')
                return
            if not _host_allowed(_v5, _v0):
                await self._reject(send, 403, 'Host 不在白名单')
                return
            if _v7 == 'OPTIONS':
                await self._preflight_ok(send, _v8)
                return
            _v3 = _v4.get(b'x-flowstudio-token', b'').decode('latin-1')
            if not _v3:
                _v1 = _v4.get(b'authorization', b'').decode('latin-1').strip()
                if _v1.lower().startswith('bearer '):
                    _v3 = _v1[7:].strip()
            _v2 = self.service.current_token
            _v9 = bool(_v2) and hmac.compare_digest(_v3, _v2)
            if not _v9:
                await self._reject(send, 401, 'token 不正确或未配置 token')
                return
        await self.inner(scope, receive, send)

    @staticmethod
    def _origin_ok(origin: str, ids, allowed_hosts) -> bool:
        if not (origin or '').strip():
            return True
        if _origin_allowed(origin, ids):
            return True
        from urllib.parse import urlparse
        _v0 = urlparse(origin.strip().lower())
        if _v0.scheme not in ('http', 'https'):
            return False
        if _v0.username or _v0.password or _v0.query or _v0.fragment or (_v0.path not in ('', '/')):
            return False
        return _host_allowed(_v0.netloc, allowed_hosts)

    @staticmethod
    async def _preflight_ok(send, origin: str) -> None:
        _v0 = [[b'access-control-allow-methods', b'GET, POST, DELETE, OPTIONS'], [b'access-control-allow-headers', b'Content-Type, Accept, Authorization, X-FlowStudio-Token, Mcp-Session-Id, Last-Event-ID'], [b'access-control-expose-headers', b'Mcp-Session-Id']]
        if (origin or '').strip():
            _v0.append([b'access-control-allow-origin', origin.strip().encode('latin-1')])
            _v0.append([b'vary', b'Origin'])
        await send({'type': 'http.response.start', 'status': 204, 'headers': _v0})
        await send({'type': 'http.response.body', 'body': b''})

    @staticmethod
    async def _reject_disconnect(send, text: str) -> None:
        await send({'type': 'http.response.start', 'status': 403, 'headers': [[b'content-type', b'text/plain; charset=utf-8'], [b'connection', b'close'], [b'x-afs-security-disconnect', b'1']]})
        await send({'type': 'http.response.body', 'body': text.encode('utf-8')})

    @staticmethod
    async def _reject(send, status: int, text: str) -> None:
        await send({'type': 'http.response.start', 'status': status, 'headers': [[b'content-type', b'text/plain; charset=utf-8']]})
        await send({'type': 'http.response.body', 'body': text.encode('utf-8')})

class McpService:

    def __init__(self, handlers: McpHandlers, transport: str='stdio', host: str='127.0.0.1', port: int=8766, token: str='', log=None, allowed_extension_ids=()):
        self.handlers = handlers
        self.handlers._on_security_disconnect = self._trigger_security_shutdown
        self.transport = transport
        self.host, self.port, self.token = (host, port, token)
        self._allowed_extension_ids = allowed_extension_ids
        self.log = log
        self.server = build_mcp_server(handlers, host=host, port=port, allowed_extension_ids=self.allowed_extension_ids, outer_auth_middleware=True)
        self._thread: threading.Thread | None = None
        self._uvicorn = None
        self._socket = None
        self.error = ''

    @property
    def allowed_extension_ids(self) -> tuple:
        _v0 = self._allowed_extension_ids() if callable(self._allowed_extension_ids) else self._allowed_extension_ids
        return tuple(_v0 or ())

    @property
    def allowed_hosts(self) -> tuple[str, ...]:
        return _effective_allowed_hosts(self.host, ALLOWED_HOSTS)

    def _host_allowed(self, host_header: str) -> bool:
        return _host_allowed(host_header, self.allowed_hosts)

    @property
    def current_token(self) -> str:
        _v0 = self.token() if callable(self.token) else self.token
        return str(_v0 or '')

    @property
    def running(self) -> bool:
        if self._thread is None or not self._thread.is_alive():
            return False
        if self.transport == 'http':
            return bool(self._uvicorn is not None and getattr(self._uvicorn, 'started', False))
        return True

    def _trigger_security_shutdown(self, reason: str) -> None:
        if self.log:
            self.log.warn('MCP安全主动断连', reason)
        if self.running:

            def _delayed_stop() -> None:
                import time as _t
                _t.sleep(0.35)
                self.stop()
            threading.Thread(target=_delayed_stop, daemon=True, name='mcp-security-disconnect').start()

    def start(self, timeout: float=10.0) -> None:
        if self.running:
            return
        self.handlers.reset_security_lockout()
        if self.transport == 'http' and (not self.current_token):
            raise ValueError('MCP HTTP 模式必须配置 token（mcp.token），无 token 免鉴权已禁用：任意本机程序/浏览器扩展可调用全部 MCP 工具')
        self.error = ''
        if self.transport != 'http':
            self._thread = threading.Thread(target=lambda: self.server.run(transport='stdio'), daemon=True, name='mcp-stdio')
            self._thread.start()
        else:
            import socket
            import time
            _v2 = socket.AF_INET6 if ':' in str(self.host) else socket.AF_INET
            _v3 = socket.socket(_v2, socket.SOCK_STREAM)
            try:
                if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                    _v3.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                _v3.bind((self.host, self.port))
                _v3.listen(128)
                _v3.setblocking(False)
            except OSError as _v1:
                _v3.close()
                self.error = f'MCP 端口 {self.host}:{self.port} 监听失败（可能被占用）：{_v1}'
                raise RuntimeError(self.error) from _v1
            self._socket = _v3
            self.port = _v3.getsockname()[1]
            self.server = build_mcp_server(self.handlers, host=self.host, port=self.port, allowed_extension_ids=self.allowed_extension_ids, outer_auth_middleware=True)
            self._thread = threading.Thread(target=self._run_http, args=(_v3,), daemon=True, name='mcp-http')
            self._thread.start()
            _v0 = time.monotonic() + max(0.1, timeout)
            while time.monotonic() < _v0:
                if getattr(self._uvicorn, 'started', False):
                    break
                if not self._thread.is_alive():
                    break
                time.sleep(0.02)
            if not self.running:
                self.error = f'MCP 未能真监听 {self.host}:{self.port}（uvicorn 启动失败或超时）'
                self.stop()
                raise RuntimeError(self.error)
        if self.log:
            self.log.info(f'MCP 接口已启动（{self.transport}' + (f' {self.host}:{self.port}/mcp' if self.transport == 'http' else '') + '）')

    def _run_http(self, sock=None) -> None:
        import uvicorn
        _v0 = _AuthMiddleware(self.server.streamable_http_app(), self)
        _v1 = uvicorn.Config(_v0, host=self.host, port=self.port, log_level='warning', log_config=None)
        self._uvicorn = uvicorn.Server(_v1)
        if sock is not None:
            self._uvicorn.run(sockets=[sock])
        else:
            self._uvicorn.run()

    def stop(self) -> None:
        if self._uvicorn is not None:
            self._uvicorn.should_exit = True
        if self._thread is not None and self._thread.is_alive() and (self.transport == 'http'):
            self._thread.join(timeout=1.0)
            if self._thread.is_alive():
                if self._uvicorn is not None:
                    self._uvicorn.force_exit = True
                if self._socket is not None:
                    try:
                        self._socket.close()
                    except OSError:
                        pass
                    self._socket = None
                self._thread.join(timeout=1.5)
        self._thread = None
        self._uvicorn = None
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None
