import { Suspense } from 'react';
import { TestPlanPage } from '@/features/test-plan/test-plan-page';
export default function Page(){ return <Suspense fallback={null}><TestPlanPage/></Suspense>; }
