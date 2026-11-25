import {render,screen,cleanup} from '@testing-library/react';
import {afterEach,describe,it,expect,vi} from 'vitest';
import {EmailDeliveryLog} from '@/features/workspace/components/email-delivery-log';
vi.mock('@/app/providers',()=>({useAppPreferences:()=>({preferences:{language:'en'}})}));
afterEach(cleanup);
describe('Email delivery log',()=>{
 it('omits tasks without email and updates pending to accepted',()=>{
  const {rerender}=render(<EmailDeliveryLog notification={null}/>);
  expect(screen.queryByRole('status')).toBeNull();
  rerender(<EmailDeliveryLog notification={{status:'pending'}}/>);
  expect(screen.getByRole('status')).toHaveTextContent('waiting');
  rerender(<EmailDeliveryLog notification={{status:'accepted_by_smtp'}}/>);
  expect(screen.getByRole('status')).toHaveTextContent('sent successfully (accepted by SMTP)');
 });
 it.each(['failed','retry','delivery_unknown','suppressed'])('does not claim success for %s',status=>{
  render(<EmailDeliveryLog notification={{status,safe_error_message:'SMTP error'}}/>);
  expect(screen.getByRole('status')).not.toHaveTextContent('successfully');
  expect(screen.getByRole('status')).toHaveTextContent('SMTP error');
 });
});
