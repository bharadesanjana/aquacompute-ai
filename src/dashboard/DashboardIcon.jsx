const paths = {
  overview: 'M3 3h8v8H3z M15 3h6v5h-6z M15 12h6v9h-6z M3 15h8v6H3z',
  connect: 'M8 3v4m8-4v4M6 7h12v3a6 6 0 0 1-6 6 6 6 0 0 1-6-6V7zm6 9v5',
  audit: 'M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12zm4.5 10.5L21 21M7 10h2l1-2 2 4 1-2h1',
  water: 'M12 3c3 4.5 7 8.4 7 12a7 7 0 1 1-14 0c0-3.6 4-7.5 7-12zm-3.5 12a3.5 3.5 0 0 0 3.5 3.5',
  optimize: 'M4 7h4m4 0h8M4 12h10m4 0h2M4 17h3m4 0h9M8 5v4m6 1v4m-4 1v4',
  impact: 'M4 20h16M5 16V9m4 7V5m6 11v-4m4 4V7',
  reports: 'M6 3h8l4 4v14H6zm8 0v5h4M9 12h6m-6 4h6',
  analysis: 'M10 3h4v4h-4zm-6 14h4v4H4zm12 0h4v4h-4zM12 7v5m-6 5v-5h12v5',
  profile: 'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm-7 16a7 7 0 0 1 14 0',
  demo: 'M4 5h16v11H9l-5 4zm4 6h.01m4 0h.01m4 0h.01',
  menu: 'M4 6h16M4 12h16M4 18h16',
  close: 'm6 6 12 12M18 6 6 18',
  sidebar: 'M3 5h18v14H3zm6 0v14',
  home: 'M3 11 12 4l9 7m-15-1v10h12V10m-8 10v-6h4v6',
  logout: 'M10 4H5v16h5m4-13 5 5-5 5m-6-5h11',
  check: 'm5 12 4 4L19 6',
  warning: 'M12 4 3 20h18zM12 9v4m0 3h.01',
  info: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 8v6m0-10h.01',
  loading: 'M20 12a8 8 0 1 1-8-8',
}

export default function DashboardIcon({ name, size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={paths[name]} />
    </svg>
  )
}
