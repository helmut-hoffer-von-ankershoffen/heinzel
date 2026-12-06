// What the shell hands to the page in its outlet: whether the calendar sidebar is open, and how to open it.
export type ShellContext = { calendarOpen: boolean; openCalendar: () => void };
