const productLinks = [
  { label: 'Features', href: '#features' },
  { label: 'How It Works', href: '#how-it-works' },
  { label: 'Get Started', href: '#get-started' },
]

const companyLinks = [{ label: 'About', href: '#about' }]

function FooterLinks({ links }) {
  return (
    <ul>
      {links.map(({ label, href }) => (
        <li key={label}>
          {href ? <a href={href}>{label}</a> : <span role="link" aria-disabled="true">{label}</span>}
        </li>
      ))}
    </ul>
  )
}

export default function Footer({ privacyHref, termsHref, linkedInHref, githubHref }) {
  const legalLinks = [
    { label: 'Privacy Policy', href: privacyHref },
    { label: 'Terms of Use', href: termsHref },
  ]
  const socialLinks = [
    { label: 'LinkedIn', href: linkedInHref },
    { label: 'GitHub', href: githubHref },
  ]

  return (
    <footer className="landing-footer">
      <div className="landing-end__inner">
        <div className="landing-footer__grid">
          <a className="navbar__brand" href="#home">
            <span className="navbar__logo" aria-hidden="true" />
            AquaCompute AI
          </a>
          <nav aria-label="Footer" className="landing-footer__groups">
            <div>
              <h2>Product</h2>
              <FooterLinks links={productLinks} />
            </div>
            <div>
              <h2>Company</h2>
              <FooterLinks links={companyLinks} />
            </div>
            <div>
              <h2>Legal</h2>
              <FooterLinks links={legalLinks} />
            </div>
          </nav>
        </div>
        <div className="landing-footer__bottom">
          <p>© {new Date().getFullYear()} AquaCompute AI. All rights reserved.</p>
          <nav aria-label="Social media">
            <FooterLinks links={socialLinks} />
          </nav>
        </div>
      </div>
    </footer>
  )
}
