import {
  ArrowDown,
  ArrowRight,
  Clock3,
  Leaf,
  MessageCircle,
  Plug,
  ShieldCheck,
  Sparkles,
  Wallet,
} from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { Brand } from "../components/ui";

export default function Home() {
  return (
    <main className="landing">
      <header className="site-header">
        <Brand />
        <nav aria-label="Main navigation" className="public-nav">
          <Link className="nav-explore" href="#how-it-works">
            How it works
          </Link>
          <Link className="nav-explore" href="/mcp">
            MCP
          </Link>
          <Link href="/login" className="button quiet">
            Log in
          </Link>
          <Link href="/signup" className="button primary">
            Get started <ArrowRight size={17} />
          </Link>
        </nav>
      </header>
      <section className="hero">
        <div className="hero-copy">
          <div className="kicker">
            <Sparkles size={15} /> AI FOOD ORDERING
          </div>
          <h1>
            Good food.
            <br />
            Just <em>ask.</em>
          </h1>
          <p className="hero-description">
            Tell Genie what you’re craving, what to avoid, and how soon you want it. Find a meal
            that fits and review every order before confirming.
          </p>
          <div className="hero-actions">
            <Link href="/genie" className="button primary large">
              Start with Genie <ArrowRight size={19} />
            </Link>
            <Link href="#how-it-works" className="button text-button">
              How it works <ArrowDown size={16} />
            </Link>
          </div>
          <div className="hero-tags">
            <span>
              <Leaf size={16} /> Diet-aware
            </span>
            <span>
              <Wallet size={16} /> Budget-friendly
            </span>
            <span>
              <Clock3 size={16} /> ETA filters
            </span>
          </div>
        </div>
        <div className="hero-art">
          <Image
            src="/genie-table.webp"
            alt="Illustrative meal with dosa, sambar and chutneys"
            fill
            priority
            sizes="(max-width: 760px) 100vw, 50vw"
          />
          <div className="hero-prompt">
            <span>
              <MessageCircle size={20} />
            </span>
            <div>
              Try asking Genie<p>“Spicy vegetarian food under ₹300.”</p>
            </div>
          </div>
        </div>
      </section>
      <section className="steps" id="how-it-works" aria-labelledby="workflow-title">
        <h2 id="workflow-title">From craving to cart</h2>
        <div className="step-grid">
          <article>
            <MessageCircle />
            <h3>Tell Genie what sounds good</h3>
            <p>
              Ask in English or Hinglish. Include a cuisine, your budget, or how soon you’d like it.
            </p>
          </article>
          <article>
            <Leaf />
            <h3>Find dishes that fit</h3>
            <p>Explore the catalog with your diet and listed allergens in mind.</p>
          </article>
          <article>
            <ShieldCheck />
            <h3>Review and confirm</h3>
            <p>See the items, total, and ETA before you approve checkout.</p>
          </article>
        </div>
      </section>
      <section className="mcp-callout">
        <Plug size={27} />
        <div>
          <h2>Connect your own assistant</h2>
          <p>Use authenticated MCP to browse and order through an external client.</p>
        </div>
        <Link className="button outline" href="/mcp">
          MCP connection guide <ArrowRight size={16} />
        </Link>
      </section>
      <footer className="site-footer">
        <Brand />
        <p>Uses the supplied catalog and simulated orders. No payments or actual deliveries.</p>
      </footer>
    </main>
  );
}
