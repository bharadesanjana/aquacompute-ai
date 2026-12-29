import './HiddenCost.css'

const costs = [
  { title: 'Energy', description: 'Power behind every workload' },
  { title: 'Water', description: 'Cooling has a hidden footprint' },
  { title: 'Waste', description: 'Idle compute still uses resources' },
]

export default function HiddenCost() {
  return (
    <section id="about" className="hidden-cost" aria-labelledby="hidden-cost-title">
      <div className="hidden-cost__inner">
        <h2 id="hidden-cost-title">The Hidden Cost of Intelligence</h2>
        <p className="hidden-cost__description">
          AI computing uses electricity, and some data centres consume water
          for cooling. Idle resources can add avoidable demand. Better visibility
          helps teams identify opportunities to reduce waste.
        </p>

        <div className="hidden-cost__cards">
          {costs.map(({ title, description }) => (
            <article className="hidden-cost__card" key={title}>
              <h3>{title}</h3>
              <p>{description}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  )
}
