export default function GetStarted({ href = '#connect' }) {
  return (
    <section className="get-started" id="get-started" aria-labelledby="get-started-title">
      <div className="landing-end__inner">
        <h2 id="get-started-title">Ready to join the green revolution?</h2>
        <p>Start with the telemetry you already collect to see where your AI workloads could use fewer resources.</p>
        <a className="get-started__button" href={href}>Get Started</a>
      </div>
    </section>
  )
}
