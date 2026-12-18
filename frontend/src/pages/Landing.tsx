import { BrandLogo } from "../components/BrandLogo";

/**
 * The home page a signed-out visitor gets at the bare address: a full-screen room photo
 * (`public/hero.jpg`), the pill bar over it, and what the product is for. The visitors
 * are sellers: the sign-in and the account form are the app's own (`#login`, `#signup`).
 */
export function Landing() {
  return (
    <div className="landing">
      <header className="land-nav">
        <a className="land-logo" href="#" aria-label="MarmorView home">
          <BrandLogo />
        </a>
        <nav className="land-links" aria-label="Main">
          <a className="land-link" href="#">Pricing</a>
          <a className="land-link" href="#">About Us</a>
          <a className="land-link" href="#">Contact Us</a>
        </nav>
        <a className="land-login" href="#login">Login</a>
        <a className="land-btn dark" href="#signup">Try For Free</a>
      </header>

      <section className="land-hero">
        <h1>Experience Every Tile Before You Buy.</h1>
        <p>
          Explore premium marble and tiles, visualize them in your own space, and make confident design decisions before
          installation.
        </p>
        <div className="land-actions">
          <a className="land-btn light" href="#signup">
            Try our visualizer
            <svg className="land-arrow" viewBox="0 0 20 20" aria-hidden="true">
              <path d="M4 10h11M10.5 5.5L15 10l-4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </a>
        </div>
      </section>
    </div>
  );
}
