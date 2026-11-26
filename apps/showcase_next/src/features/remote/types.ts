export type DeviceInfo = { serial:string; model?:string|null; state:string; is_busy:boolean; busy_session_id?:string|null; controllable:boolean; uncontrollable_reason?:string|null };
export type RemoteState = { serial:string; state:string; controllable:boolean; reason?:string|null; text_input_error?:string|null };
