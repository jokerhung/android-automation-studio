from unittest.mock import MagicMock, patch

from admin_console.services.email_notification_service import EmailNotificationService


def test_session_status_uses_run_snapshot_and_exposes_only_safe_fields():
    repo = MagicMock()
    service = EmailNotificationService(repository=repo)
    with patch('admin_console.services.email_notification_service.schedule_repo') as schedules:
        schedules.get_run_by_session.return_value = None
        assert service.status_for_session('s') is None
        schedules.get_run_by_session.return_value = {'id': 'r', 'task_snapshot': {'email_enabled': False}}
        assert service.status_for_session('s') is None
        repo.get_for_run.assert_not_called()
        schedules.get_run_by_session.return_value['task_snapshot']['email_enabled'] = True
        repo.get_for_run.return_value = None
        assert service.status_for_session('s') == {'status': 'pending'}
        repo.get_for_run.return_value = {'status': 'accepted_by_smtp', 'attempt_count': 1, 'accepted_at': 'now', 'rendered_body': 'private'}
        result = service.status_for_session('s')
        assert result['status'] == 'accepted_by_smtp'
        assert 'rendered_body' not in result
