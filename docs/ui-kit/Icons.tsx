const base = { fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, 'aria-hidden': true };

export const ChevronLeft = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" {...base}><path d="M15 18l-6-6 6-6" /></svg>
);
export const ChevronRight = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" {...base}><path d="M9 18l6-6-6-6" /></svg>
);
export const PhoneIcon = () => (
  <svg width="17" height="17" viewBox="0 0 24 24" {...base}>
    <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z" />
  </svg>
);
export const PinIcon = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" {...base}><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></svg>
);
export const ClockIcon = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" {...base}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>
);
export const CheckIcon = () => (
  <svg width="26" height="26" viewBox="0 0 24 24" {...base} strokeWidth={2.2}><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
);
