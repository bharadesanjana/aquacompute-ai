import './Features.css'

const features = [
  {
    title: 'AI Usage Monitoring',
    description: 'Monitor GPU usage and energy with available telemetry.',
    icon: <path d="M3 12h4l3-8 4 16 3-8h4" />,
  },
  {
    title: 'Water Footprint Estimation',
    description: 'Estimate water footprint using energy use and cooling assumptions.',
    icon: <path d="M12 3c-3 4-7 8-7 12a7 7 0 0 0 14 0c0-4-4-8-7-12Z" />,
  },
  {
    title: 'Intelligent Waste Detection',
    description: 'Flag potentially idle or inefficient workloads using available data.',
    icon: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 8v4m0 4h.01" />
      </>
    ),
  },
  {
    title: 'AI Workload Optimization',
    description: 'Intelligent recommendations and user-approved workload actions.',
    icon: <path d="m13 2-9 12h7l-1 8 10-12h-7l1-8Z" />,
  },
]

export default function Features() {
  return (
    <section id="features" className="features" aria-labelledby="features-title">
      <div className="features__inner">
        <h2 id="features-title">Engineered for Sustainability</h2>
        <p className="features__subtitle">Our platform provides a full-stack solution for green AI.</p>

        <div className="features__cards">
          {features.map(({ title, description, icon }) => (
            <article className="features__card" key={title}>
              <span className="features__icon">
                <svg
                  width="24"
                  height="24"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.75"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                  focusable="false"
                >
                  {icon}
                </svg>
              </span>
              <h3>{title}</h3>
              <p>{description}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  )
}
