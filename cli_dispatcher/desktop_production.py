"""Production owns persistent state and one prepared Native Messaging channel."""
from pathlib import Path

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.native_channel import (
    ChannelError, ChannelLease, publish_bridge_generation, read_config, runtime_epoch,
)
from cli_dispatcher.project_catalog import ProjectCatalog
from cli_dispatcher.storage_root import is_production, sandbox_root


class ProductionService(DesktopService):
    production = True

    def close(self):
        if self.busy:
            raise RuntimeError('Сначала остановите текущую задачу')
        self.closed = True
        hub = getattr(self, '_multi_agent_hub', None)
        if hub is not None:
            hub.stop_and_wait()
        super().close()
        self.channel_lease.release()


def _production_provider(_project):
    raise ValueError('Production использует исполнителей из реестра через Native Messaging')


def make_production_service(root: Path, *, channel_dir: Path | None = None) -> ProductionService:
    root = Path(root).resolve()
    channel = Path(channel_dir or root).resolve()
    sandbox_channel = Path(__file__).resolve().parents[1] / 'work' / 'chrome-handoff-install'
    for sandbox in (sandbox_root().resolve(), sandbox_channel.resolve()):
        if any(path.is_relative_to(sandbox) or sandbox.is_relative_to(path) for path in (root, channel)):
            raise ChannelError('sandbox_channel_conflict')
    if not is_production(root) or (root / 'BRIDGE_R2_SANDBOX').exists():
        raise ChannelError('production_root_not_initialized')
    state = root / 'state'
    if state.resolve() != state or (channel / 'config.json').resolve() != channel / 'config.json':
        raise ChannelError('production_path_redirected')
    if state == channel or channel.is_relative_to(state):
        raise ChannelError('native_channel_inside_state')
    config_path = channel / 'config.json'
    initial = read_config(config_path)
    runtime_epoch(config_path, initial, required=True)
    lease = ChannelLease(channel).acquire()
    service = None
    try:
        config = read_config(config_path)
        runtime_epoch(config_path, config, required=True)
        if config.get('gpt_channel_registry') == 'isolated':
            publish_bridge_generation(channel)
        from experiments.chrome_handoff.native_store import NativeStore

        catalog = ProjectCatalog(state / 'project_catalog.json')
        projects = [Path(row['path']) for row in catalog.list_projects()
                    if not catalog.binding_for(row['path']).archived]
        service = ProductionService(state, projects, _production_provider, '',
                                    chrome_session_id=config['pin'], is_fixture=False,
                                    extension_config_dir=channel)
        service.channel_lease = lease
        NativeStore(config['inbox'], config['pin'], epoch_enabled=True)
        service._multi_agent()
        returns = service._gpt_return()
        if config.get('gpt_channel_registry') != 'isolated':
            # One channel: startup may archive returns stamped with the single binding.
            # Isolated mode has no single binding, so a startup sweep by config would
            # archive other chats' waiting results. Their own poll screens them.
            returns.queue.archive_stale_returns(service._native_epoch())
        service._recover_saved_returns()
        returns.process_ready()
        if returns.relay_health != 'ready':
            raise ChannelError('production_return_endpoint_unavailable')
        return service
    except Exception:
        if service is None:
            lease.release()
        else:
            service.close()
        raise
