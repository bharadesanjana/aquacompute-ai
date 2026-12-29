import { useId, useRef, useState } from 'react'

const links = [
  { label: 'Home', href: '#home' },
  { label: 'About', href: '#about' },
  { label: 'Features', href: '#features' },
  { label: 'How It Works', href: '#how-it-works' },
]

export default function Navbar({ loginHref, getStartedHref = '#get-started' }) {
  const [isOpen, setIsOpen] = useState(false)
  const menuId = useId()
  const toggleRef = useRef(null)

  function closeMenu() {
    if (isOpen && toggleRef.current?.getClientRects().length) {
      toggleRef.current.focus({ preventScroll: true })
    }
    setIsOpen(false)
  }

  function handleKeyDown(event) {
    if (event.key === 'Escape' && isOpen) {
      closeMenu()
    }
  }

  return (
    <header id="home" className="navbar" onKeyDown={handleKeyDown}>
      <nav className="navbar__inner" aria-label="Primary">
        <a className="navbar__brand" href="#home" onClick={closeMenu}>
          <span className="navbar__logo" aria-hidden="true" />
          AquaCompute AI
        </a>

        <button
          ref={toggleRef}
          className="navbar__toggle"
          type="button"
          aria-label={isOpen ? 'Close navigation menu' : 'Open navigation menu'}
          aria-expanded={isOpen}
          aria-controls={menuId}
          onClick={() => setIsOpen((open) => !open)}
        >
          <span className="navbar__toggle-icon" aria-hidden="true" />
        </button>

        <div id={menuId} className="navbar__menu" data-open={isOpen}>
          <ul className="navbar__links">
            {links.map(({ label, href }) => (
              <li key={href}>
                <a href={href} onClick={closeMenu}>{label}</a>
              </li>
            ))}
          </ul>

          <div className="navbar__actions">
            {loginHref ? (
              <a className="navbar__button" href={loginHref} onClick={closeMenu}>Login</a>
            ) : (
              <button className="navbar__button" type="button" disabled>Login</button>
            )}
            <a className="navbar__button navbar__button--solid" href={getStartedHref} onClick={closeMenu}>
              Get Started
            </a>
          </div>
        </div>
      </nav>
    </header>
  )
}
