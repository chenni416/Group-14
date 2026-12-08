import type { Member } from '@/types';

export const isLead = (member: Member | undefined) => member?.role === 'Leader';
