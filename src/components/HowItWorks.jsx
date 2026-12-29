const steps = [
  { id: 'connect', title: 'Connect', description: 'Connect your workload telemetry sources.' },
  { id: 'monitor', title: 'Monitor', description: 'Track GPU usage and estimate energy and water footprints.' },
  { id: 'detect', title: 'Detect', description: 'Identify workloads that may be idle or inefficient.' },
  { id: 'optimize', title: 'Optimize', description: 'Review recommendations and approve the changes you want to make.' },
  { id: 'measure', title: 'Measure', description: 'Compare footprint estimates over time to assess the impact of changes.' },
]

export default function HowItWorks() {
  return (
    <section className="workflow" id="how-it-works" aria-labelledby="workflow-title">
      <div className="landing-end__inner">
        <h2 id="workflow-title">How It Works</h2>
        <ol className="workflow__steps">
          {steps.map(({ id, title, description }, index) => (
            <li id={id} key={id}>
              <span className="workflow__number" aria-hidden="true">{index + 1}</span>
              <h3>{title}</h3>
              <p>{description}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}
