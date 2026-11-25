'use client';
import { useAppPreferences } from '@/app/providers';

export function EmailDeliveryLog({notification}:{notification:unknown}) {
  const {preferences}=useAppPreferences();
  if(!notification || typeof notification!=='object')return null;
  const item=notification as Record<string,unknown>;
  const status=String(item.status??'pending');
  const vi=preferences.language==='vi';
  const messages:Record<string,[string,string]>={
    accepted_by_smtp:['Email sent successfully (accepted by SMTP).','Gửi email thành công (máy chủ SMTP đã chấp nhận).'],
    failed:['Email delivery failed.','Gửi email thất bại.'],
    pending:['Email is waiting to be sent.','Email đang chờ gửi.'],
    sending:['Sending email…','Đang gửi email…'],
    retry:['Email delivery failed; waiting to retry.','Gửi email chưa thành công; đang chờ thử lại.'],
    suppressed:['Email was not sent: notifications are disabled.','Email không được gửi: thông báo đã bị tắt.'],
    delivery_unknown:['Email delivery could not be confirmed.','Chưa xác định được kết quả gửi email.'],
    report_incomplete:['Email delivery failed: report is incomplete.','Gửi email thất bại: báo cáo chưa đầy đủ.'],
    attachment_too_large:['Email delivery failed: attachment is too large.','Gửi email thất bại: tệp đính kèm quá lớn.'],
  };
  const message=(messages[status]??['Email status is unavailable.','Chưa có trạng thái gửi email.'])[vi?1:0];
  return <div className="execution-narrative execution-result" role="status" aria-live="polite" data-email-status={status}><p>{message}{status!=='accepted_by_smtp'&&typeof item.safe_error_message==='string'&&item.safe_error_message?` ${item.safe_error_message}`:''}</p></div>;
}
