import { useEffect, useSyncExternalStore } from 'react'
import Features from './components/Features'
import Footer from './components/Footer'
import GetStarted from './components/GetStarted'
import Hero from './components/Hero'
import HiddenCost from './components/HiddenCost'
import HowItWorks from './components/HowItWorks'
import Navbar from './components/Navbar'
import AccountArea from './auth/AccountArea'
import './App.css'
import './LandingEnd.css'

function subscribeToHash(listener) {
  window.addEventListener('hashchange', listener)
  return () => window.removeEventListener('hashchange', listener)
}

function currentHash() {
  return window.location.hash.slice(1)
}

function LandingPage() {
  useEffect(() => {
    document.getElementById(currentHash() || 'home')?.scrollIntoView({ behavior: 'instant' })
  }, [])

  return (
    <>
      <Navbar loginHref="#/login" getStartedHref="#/register" />
      <main>
        <Hero />
        <HiddenCost />
        <Features />
        <HowItWorks />
        <GetStarted href="#/register" />
      </main>
      <Footer />
    </>
  )
}

export default function App() {
  const path = useSyncExternalStore(subscribeToHash, currentHash)
  return path === '/login' || path === '/register' || path === '/dashboard' || path.startsWith('/dashboard/')
    ? <AccountArea path={path} />
    : <LandingPage />
}
