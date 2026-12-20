<!-- /founder:pricing-strategy · 2026-12-20 · input: (none; product and payer taken from CLAUDE.md and TELOS) -->

# Pricing strategy: Marble Visualizer

Assumption: you have no pricing idea yet, so none is judged here.
Assumption: payers are small and mid-size tile and stone shops. The founder is in Nepal, so first sellers are likely in South Asia. Prices are in USD and should be charged in local currency.
Assumption: no seller has paid yet (TELOS G0), and the app runs on a home PC behind a Cloudflare tunnel today.
Assumption: the customer in the showroom has no account, so one shop is one buyer.

**Blocker before any invoice:** your own 2026-12-11 licence note (not legal advice) says several vision models in the pipeline are research or non-commercial only. Resolve that first. If you swap to commercially licensed models, re-run section 4.

## 1. Pricing model

| Model | Fit | Why |
|---|---|---|
| Flat subscription per shop | 4 | Sellers want one fixed bill. Marginal cost is tiny, so a cap is enough. |
| Freemium | 4 | Roomvo's tile visualizer is free for dealers, so a free way in is needed. |
| Credits | 3 | Matches the scan cost, but a balance counter in front of a customer is friction. |
| Usage-based | 2 | A scan costs under 1 cent (section 4). A meter costs more to run than it earns. |
| Per-seat | 2 | One tablet in a showroom. Seats undercount the value. |
| One-time purchase | 2 | GPU and storage keep costing every month. |

**Recommend:** flat monthly price per shop, a free tier, and a monthly cap on new room scans. Tile switches on a scanned room need no model, so only scans are capped.

## 2. Tiers

| | Free | Pro | Business |
|---|---|---|---|
| Monthly | $0 | $29 | $79 |
| Annual | $0 | $290 ($24.17/mo) | $790 ($65.83/mo) |
| Annual discount | n/a | 16.7% (2 months free) | 16.7% |
| Room scans per month | 15 | 150 | 500 |
| Tiles in catalogue | 20 | 500 | Unlimited |
| Logins | 1 | 1 | 5 |
| Surfaces | Floor and wall | Floor, wall, countertop with slab edge, splits | Same as Pro |
| Other | Watermark on renders | No watermark, tile photo scan, 50 saved presets | Own logo, shared presets, room links, CSV tile import |

- **Free upgrade trigger:** the watermark, the 15-scan cap, and no countertop. A shop that shows a customer a watermarked render a few times will pay to remove it.
- **Pro upgrade trigger:** a second staff member who needs a login, or more than 150 scans in a month.
- **Business:** self-serve up to 5 logins. A chain with 3 or more showrooms is sales-led, quoted by hand. Do not build that tier yet.

## 3. Competitor prices (checked 2026-12-20)

| Competitor | Price | Source | Us relative to them |
|---|---|---|---|
| Roomvo tile visualizer | Free for dealers, no limits stated | [page](https://get.roomvo.com/solutions/visualizer-tile-retailers/) (opened) | Above. Hardest anchor, see risk below. |
| Roomvo Omnify+ storefront | $349/mo ($250 with co-op), reported | Search summary only, page not opened, treat as unverified | Far below. A storefront bundle, not a visualizer alone. |
| Wizart Room Visualizer (Shopify) | ₹27,620 / ₹46,096 / ₹64,571 per month, about $298 / $498 / $697 at the page's rate of 1 INR = 0.0108 USD. Limits 1,500 to 10,000 SKUs, 5,000 to 30,000 renders. 7-day trial | [page](https://apps.shopify.com/ar-visualizer) (opened) | About 10x below. Pro at $29 is roughly ₹2,700. |
| HomeVisioner (Shopify) | $14.99 Starter, $49.99 Growth, plus usage | [page](https://apps.shopify.com/homevisioner-visualizer), search summary only, unverified | Between them. |
| ReimagineHome (Shopify) | Free, $49 Lite (150 visualizations/mo), $249 Basic | [page](https://apps.shopify.com/reimaginehome-room-visualizer), search summary only, unverified | Pro is below Lite at the same 150 cap. |
| TilesView | Conflicting: $114 and $234 per month in one summary, $299 in others. Capterra returned 403 | [Capterra](https://www.capterra.com/p/247545/TilesView/), not read | Not found. Get a quote before trusting any number. |

**Risk:** if Roomvo's free tier already does what a small shop needs, $29 is hard to defend. I did not verify what the free tier lacks. Your edge may be the seller's own tile photos, manual fixing, and countertop slab edges. Test it in your first 10 conversations: show a seller both and ask which they would pay for.

## 4. Unit economics

All costs below are **estimates**. None came from a bill.

- GPU time per scan: about 10 s. Estimate, from the README's per-model timings (Marigold 2.5 s, MoGe about 1 s) plus labelling and segmentation.
- Rented 24 GB GPU: $0.50/hr. Estimate.
- Marginal GPU cost per scan: 10 / 3600 x $0.50 = $0.0014. I use $0.007 (5x) for queueing and idle overhead.
- Storage: about $0.10 per Pro shop per month. Estimate.
- Card fees: 2.9% + $0.30 per charge. Estimate, check your processor and country.
- Support: $2 on Pro, $5 on Business, as a placeholder for your time.

| | Free | Pro $29 | Business $79 |
|---|---|---|---|
| Scans x $0.007 | $0.11 | $1.05 | $3.50 |
| Storage | $0.05 | $0.10 | $0.40 |
| Card fees | $0 | $1.14 | $2.59 |
| Support | $0 | $2.00 | $5.00 |
| Cost per shop | $0.16 | $4.29 | $11.49 |
| Gross margin | n/a | 85% | 85% |

**Fixed cost:** a rented GPU is 730 hr x $0.50 = $365, plus about $20 for domain and backup storage = about **$385/mo**. On your home PC it is about $30, power and domain, estimate.

**Break-even:** Pro only: 385 / (29 - 4.29) = 15.6, so **16 shops**. Business only: 385 / (79 - 11.49) = 5.7, so **6 shops**. On the home PC, 2 Pro shops cover it.

**Target blended ARPU:** a 75/25 Pro/Business mix gives 0.75 x 29 + 0.25 x 79 = $41.50. If 40% pay annually at 16.7% off, the average is 41.50 x (1 - 0.4 x 0.167) = **about $39**.

## 5. Psychology

1. **Anchor:** Business at $79 makes Pro look cheap. Outside the page, name the market anchor: tools like Wizart start near $298/mo.
2. **Decoy:** Free is the decoy. The watermark and the missing countertop make the gap to Pro visible in every demo. Business is not a decoy, it is for multi-staff shops.
3. **Annual framing:** show "$24.17/mo, 2 months free" and put the annual price first on the Pro card. Monthly stays visible but smaller.

## 6. Launch vs scale pricing

- **First 90 days:** Pro at **$15/mo** for the first 10 shops, locked while the account stays active. In return: a 20-minute feedback call and permission to name the shop. A paid $15 proves willingness to pay. A free pilot proves nothing. Your G0 needs one real payment, so take it at $15 rather than wait for $29.
- **Grandfathering:** the first 10 keep $15 as long as they stay subscribed. The cost is $14 a month per shop, which is small next to the evidence.
- **Raising prices:** raise new-customer Pro from $29 to $39 when any one of these happens. (a) 20 or more paying shops and a free-to-Pro conversion above 25% for 2 months in a row (my threshold, not a benchmark). (b) Gross margin falls below 75%, for example after a model swap for licensing. (c) Shops hit the 150-scan cap and ask for more. Give existing shops 60 days notice and keep their current price for 12 months.
