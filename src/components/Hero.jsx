import './Hero.css'

const metrics = [
  { value: '24.8 kWh', label: 'Energy estimate' },
  { value: '18.6 L', label: 'Water estimate' },
  { value: '12 jobs', label: 'Idle workloads' },
]

export default function Hero() {
  return (
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero__inner">
        <div className="hero__copy">
          <p className="hero__badge">Smarter AI. Less Waste. A Greener Future.</p>
          <h1 id="hero-title">
            Make AI Smarter.<br />
            Make Computing<br />
            More Sustainable.
          </h1>
          <p className="hero__description">
            AquaCompute uses available telemetry to monitor AI workloads, estimate energy and
            water footprints, and recommend ways to reduce unnecessary computing.
          </p>
          <div className="hero__actions">
            <a className="hero__button hero__button--solid" href="#/dashboard">Explore Platform</a>
            <a className="hero__button" href="#/register">Get Started</a>
          </div>
        </div>

        <section className="hero__overview" aria-labelledby="environmental-overview">
          <h2 id="environmental-overview">Environmental Overview — Illustrative Demo Data</h2>
          <div className="hero__illustration" aria-hidden="true">
            <div className="hero__leaf" />
            <div className="hero__racks">
              {[0, 1, 2].map((rack) => (
                <div className="hero__rack" key={rack}>
                  <span />
                  <span />
                  <span />
                </div>
              ))}
            </div>
          </div>
          <dl className="hero__metrics">
            {metrics.map(({ value, label }) => (
              <div className="hero__metric" key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
    </section>
  )
}
