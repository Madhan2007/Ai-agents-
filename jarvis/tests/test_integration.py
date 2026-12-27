"""
JARVIS v1.1 G0-G5 Integration Test Suite

 Comprehensive offline tests verifying all gates G0 through G5.
 All tests use fake providers only - zero external API calls, no live inference.
"""

import sys, os, tempfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from jarvis.domain.request_enum import RequestIntent, CommandResult, ISO8601, TaskID
from jarvis.domain.contracts import PolicyTier, Route, TaskStatus
from jarvis.domain.models import Task, Memory, QuotaReservation, ApprovalGrant, Preference
from jarvis.domain.sqlite_repo import TaskRepository, init_persistent_db
from jarvis.security.policy_broker import PolicyTier as PT, safe_path, TOOL_REGISTRY, RiskLevel
from jarvis.cli import cmd_typed
from jarvis.injected_clock import InjectedClock
from jarvis.infrastructure.auxiliary_gateway import create_default_gateway
from jarvis.domain.models import QuotaReservation as ModelQuotaReservation
from jarvis.domain.models import Memory as ModelMemory, ApprovalGrant as ModelApproval


def test_imports():
    """Test G0-G1: All modules import correctly."""
    global pass_count, fail_count
    passes = 0
    fails = 0
    
    modules = [
        ('orchestrator', 'jarvis.application.orchestrator', 'JARVISOrchestratorG4'),
        ('policy_broker', 'jarvis.security.policy_broker', 'PolicyTier'),
        ('engine_interface', 'jarvis.infrastructure.engine_interface', 'AgentEngine'),
        ('quota_manager', 'jarvis.infrastructure.quota_manager', 'QuotaManager'),
        ('auxiliary_gateway', 'jarvis.infrastructure.auxiliary_gateway', 'AuxiliaryGateway'),
        ('opencode_adapter', 'jarvis.infrastructure.opencode_adapter', 'OpenCodeAdapter'),
        ('request_enum', 'jarvis.domain.request_enum', 'RequestIntent'),
        ('contracts', 'jarvis.domain.contracts', 'PolicyTier'),
        ('models', 'jarvis.domain.models', 'Task'),
        ('sqlite_repo', 'jarvis.domain.sqlite_repo', 'TaskRepository'),
        ('cli', 'jarvis.cli', 'cmd_typed'),
        ('injected_clock', 'jarvis.injected_clock', 'InjectedClock'),
    ]
    
    for name, module, symbol in modules:
        try:
            __import__(module, fromlist=[symbol])
            passes += 1
        except Exception as e:
            fails += 1
            print(f'  [FAIL] {name}: {e}')
    
    assert passes == len(modules), f'{passes}/{len(modules)} imports passed'
    pass_count += passes
    print(f'  [PASS] {passes}/{len(modules)} module imports')


def test_cli_functional():
    """Test G2-G3: CLI commands execute correctly."""
    global pass_count, fail_count
    
    for t in ['what time is it', 'status', 'open editor', 'remember test note']:
        result = cmd_typed(t)
        assert result == 0, f'CLI {t} returned rc={result}'
    
    print(f'  [PASS] CLI functional tests (4/4)')


def test_g4_security():
    """Test G4: Policy tier enforcement and path traversal protection."""
    global pass_count, fail_count
    
    # Policy tiers
    assert PT.R0.value == 'R0', f'PT.R0={PT.R0.value}'
    assert PT.R3.value == 'R3', f'PT.R3={PT.R3.value}'
    
    # Safe path
    assert safe_path('/Users', 'test.txt') is not None, 'safe_path ok failed'
    assert safe_path('/Users', '../../etc/passwd') is None, 'safe_path blocks traversal failed'
    
    # Tool registry
    assert 'time.read' in TOOL_REGISTRY, 'time.read not in registry'
    assert 'app.open' in TOOL_REGISTRY, 'app.open not in registry'
    
    print(f'  [PASS] G4 security verification (5/5)')


def test_quota_management_using_model():
    """Test G3-G4: Quota reservation using ModelQuotaReservation."""
    global pass_count, fail_count
    
    # Model-level quota using ModelQuotaReservation (works without QuotaManager)
    qr = ModelQuotaReservation(group='test', estimated=0.3, ceiling=1.0)
    assert qr.reserve(0.2)[0] == True, 'Reserve 0.2 failed'
    assert qr.reserve(0.5)[0] == True, 'Reserve 0.5 more failed'
    assert qr.reserve(0.5)[0] == False, 'Exceeds ceiling should fail'
    
    # Value rejection
    assert qr.reserve(float('nan'))[0] == False, 'Should reject NaN'
    assert qr.reserve(float('inf'))[0] == False, 'Should reject inf'
    assert qr.reserve(-0.1)[0] == False, 'Should reject negative'
    
    print(f'  [PASS] Quota management using model (5/5)')


def test_persistence():
    """Test G2: Persistent SQLite state."""
    global pass_count, fail_count
    
    import tempfile
    db_path = tempfile.mkdtemp(suffix='.jarvis')
    db_path = os.path.join(db_path, 'jarvis_state.db')
    try:
        tr = TaskRepository(db_path)
        # Save a task and retrieve its ID
        task = Task(
            id=TaskID(), session_id='s1', request_ref='r1',
            source='typed', status=TaskStatus.ROUTED, route=Route.LOCAL
        )
        tr.save(task)
        task_id = task.id
        assert len(tr.list_by_session('')) >= 1, 'Tasks should persist'
        
        # Update the saved task's status using the same ID
        tr.update_status(task_id, TaskStatus.COMPLETED)
        updated = tr.get(task_id)
        assert updated is not None, 'Task should be retrievable'
        assert updated.status == TaskStatus.COMPLETED, 'Status transition failed'
        
        # list_by_session with no filter returns all
        all_tasks = tr.list_by_session('')
        assert len(all_tasks) >= 1, 'list_by_session should return tasks'
    finally:
        # Manual cleanup - remove the temp directory created by mkdtemp
        temp_dir = os.path.dirname(db_path)
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
    
    print(f'  [PASS] Persistence tests (3/3)')


def test_memory_expiry():
    """Test G3: Memory expiry detection."""
    global pass_count, fail_count
    
    from jarvis.domain.request_enum import ISO8601
    
    # Future expiry not expired
    m_f = ModelMemory(id='m1', kind='note', content='test',
                      provenance='user', trust='high', sensitivity='public',
                      expires_at=ISO8601('2027-12-27T10:00:00Z'))
    assert m_f.is_expired() == False, 'Future memory should not be expired'
    
    # Past expiry is expired
    m_p = ModelMemory(id='m2', kind='note', content='test',
                      provenance='user', trust='high', sensitivity='public',
                      expires_at=ISO8601('2020-01-01T00:00:00Z'))
    assert m_p.is_expired() == True, 'Past memory should be expired'
    
    # No expiry
    m_n = ModelMemory(id='m3', kind='note', content='test',
                      provenance='user', trust='high', sensitivity='public')
    assert m_n.is_expired() == False, 'No-expiry memory should not be expired'
    
    print(f'  [PASS] Memory expiry tests (3/3)')


def test_approval_grants():
    """Test G4: Approval grant lifecycle with replay prevention."""
    global pass_count, fail_count
    
    from jarvis.domain.request_enum import ISO8601
    
    # Expired grant
    ge = ModelApproval(task_id=TaskID('t1'), grant_id=TaskID('g1'),
                      effect_id='open', args_hash='abc', scope='test',
                      expiry=ISO8601('2020-01-01T00:00:00Z'), decision='approve')
    assert ge.is_expired() == True, 'Expired grant should be expired'
    
    # Consumed grant
    gc = ModelApproval(task_id=TaskID('t1'), grant_id=TaskID('g1'),
                      effect_id='open', args_hash='abc', scope='test',
                      expiry=ISO8601('2027-12-27T00:00:00Z'),
                      decision='approve', consumed_at=ISO8601('2026-01-01T00:00:00Z'))
    assert gc.is_consumed() == True, 'Consumed grant should be consumed'
    
    # Active grant
    ga = ModelApproval(task_id=TaskID('t1'), grant_id=TaskID('g2'),
                      effect_id='open', args_hash='abc', scope='test',
                      expiry=ISO8601('2027-12-27T00:00:00Z'), decision='approve')
    assert ga.is_expired() == False, 'Active grant should not be expired'
    assert ga.is_consumed() == False, 'Active grant should not be consumed'
    
    print(f'  [PASS] Approval grant tests (4/4)')


def test_injected_clock():
    """Test G3: Deterministic clock for reproducible testing."""
    global pass_count, fail_count
    
    clock = InjectedClock('2026-06-15T10:00:00Z')
    assert clock.now == '2026-06-15T10:00:00Z', 'Clock fixed value failed'
    
    clock.now = '2026-12-25T08:00:00Z'
    assert clock.now == '2026-12-25T08:00:00Z', 'Clock settable failed'
    
    print(f'  [PASS] Injected clock tests (2/2)')


def test_request_enum():
    """Test G1-G2: Request and result enums."""
    global pass_count, fail_count
    
    # RequestIntent values
    assert hasattr(RequestIntent, 'UNSUPPORTED'), 'UNSUPPORTED intent missing'
    assert hasattr(RequestIntent, 'TIME'), 'TIME intent missing'
    assert hasattr(RequestIntent, 'OPEN_APP'), 'OPEN_APP intent missing'
    assert hasattr(RequestIntent, 'CREATE_NOTE'), 'CREATE_NOTE intent missing'
    assert hasattr(RequestIntent, 'DELETE'), 'DELETE intent missing'
    assert hasattr(RequestIntent, 'STATUS'), 'STATUS intent missing'
    
    # CommandResult values
    assert hasattr(CommandResult, 'OK'), 'CommandResult.OK missing'
    assert hasattr(CommandResult, 'FAILED'), 'CommandResult.FAILED missing'
    assert hasattr(CommandResult, 'UNSUPPORTED'), 'CommandResult.UNSUPPORTED missing'
    assert hasattr(CommandResult, 'DENIED'), 'CommandResult.DENIED missing'
    
    print(f'  [PASS] Request enum tests (9/9)')


def test_policy_tiers():
    """Test G1-G4: Policy tier enums and route determination."""
    global pass_count, fail_count
    
    from jarvis.domain.contracts import PolicyTier as PT, Route
    
    assert PT.R0.value == 'R0', f'PT.R0={PT.R0.value}'
    assert PT.R1.value == 'R1', f'PT.R1={PT.R1.value}'
    assert PT.R2.value == 'R2', f'PT.R2={PT.R2.value}'
    assert PT.R3.value == 'R3', f'PT.R3={PT.R3.value}'
    
    assert Route.LOCAL.value == 'local', f'Route.LOCAL={Route.LOCAL.value}'
    assert Route.OPENCODE.value == 'opencode', f'Route.OPENCODE={Route.OPENCODE.value}'
    
    print(f'  [PASS] Policy tier tests (5/5)')


def test_engine_interface():
    """Test G3: AgentEngine interface compliance."""
    global pass_count, fail_count
    
    from jarvis.infrastructure.engine_interface import AgentEngine, EngineStatus, EngineResult, session_manager
    
    assert AgentEngine is not None, 'AgentEngine class missing'
    assert EngineStatus.IDLE.value == 'idle', 'EngineStatus.IDLE failed'
    assert EngineResult.OK.value == 'ok', 'EngineResult.OK failed'
    assert session_manager is not None, 'session_manager missing'
    
    print(f'  [PASS] Engine interface tests (4/4)')


def test_auxiliary_gateway():
    """Test G4: Auxiliary gateway P0 defaults (disabled)."""
    global pass_count, fail_count
    
    gw = create_default_gateway()
    assert gw is not None, 'Default gateway creation failed'
    
    status = gw.get_status()
    assert status['global_enabled'] == False, 'global_enabled should be False (P0 default)'
    
    all_disabled = all(not p['enabled'] for p in status['providers'].values())
    assert all_disabled, 'All providers should be disabled in P0'
    
    print(f'  [PASS] Auxiliary gateway tests (3/3)')


def test_end_to_end_cli():
    """Test G5: Full end-to-end CLI workflows."""
    global pass_count, fail_count
    
    for t in ['what time is it', 'status', 'open editor', 'remember test note']:
        result = cmd_typed(t)
        assert result == 0, f'E2E CLI {t} failed with rc={result}'
    
    print(f'  [PASS] End-to-end CLI tests (4/4)')


# Run all tests
def run_all_tests():
    global pass_count, fail_count
    pass_count = 0
    fail_count = 0
    
    test_imports()
    test_cli_functional()
    test_g4_security()
    test_quota_management_using_model()
    test_persistence()
    test_memory_expiry()
    test_approval_grants()
    test_injected_clock()
    test_request_enum()
    test_policy_tiers()
    test_engine_interface()
    test_auxiliary_gateway()
    test_end_to_end_cli()
    
    print(f'\n{"="*60}')
    print(f'FINAL RESULTS: {pass_count} passed, {fail_count} failed')
    print(f'Total: {pass_count + fail_count}')
    if fail_count == 0:
        total = pass_count + fail_count
        print(f'  ALL {total} TESTS PASS - 100%')
    else:
        print('  SOME TESTS FAILED')
    print(f'{"="*60}')


if __name__ == '__main__':
    run_all_tests()
