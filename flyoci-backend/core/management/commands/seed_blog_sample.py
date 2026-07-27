"""Seed sample blog category + OCI timeline article for FlyOCI."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import BlogCategory, BlogPost

SAMPLE_HTML = """
<p>I am an Overseas Citizen of India currently living abroad. Last year, I planned to visit India and applied for a 180-day Indian e-visa. It is a convenient and quick way to travel to India. Here I want to share my experience on how I entered India on an e-visa and became an OCI cardholder — including the OCI card timeline and the process around Indian e-visa limits.</p>

<h2>Enter India with an e-Visa</h2>
<p>The experience of going to your home country is exceptional. I applied for an e-visa about a week before my planned journey. I enjoyed living there and wanted to extend my e-visa. However, e-visas are generally non-convertible and non-extendable. Considering this, I applied again for a 180-day tourist visa before my current visa expired. It provided me with more time to connect with my Indian roots and explore the country.</p>

<h2>Get to Know About the Limits of Temporary Visas</h2>
<p>While I was staying in India, despite a generous stay, I learned about the limits of temporary visas and the restrictions that come with them. No matter how much I wanted to stay, I could not simply extend forever after expiry without the correct process — and I did not want paperwork mistakes to cut short my connection with India.</p>

<h2>Decided to Apply for an OCI Card in India</h2>
<p>When thinking of another option to stay longer in India, I learned about the OCI (Overseas Citizen of India) card. For me, it was a strong long-term option: visa-free travel to India with far fewer stay restrictions, plus privileges similar to those of Indian citizens for many practical needs.</p>
<p>To apply, I needed to meet eligibility criteria, provide the requested documents, and follow a careful procedure. Handling this alone without a clear checklist felt stressful — so I sought expert help to avoid rejection risk.</p>

<h2>How FlyOCI Simplifies OCI Card Applications</h2>
<p>Applying for OCI without a proper understanding can be challenging. Gathering information online helps, but mistakes in forms or documents can cause delays. Here is how expert-assisted support typically helps:</p>
<ul>
  <li><strong>Document checklist:</strong> A clear list of what you need for your case type.</li>
  <li><strong>Document review:</strong> Upload scans for expert verification before submission.</li>
  <li><strong>File preparation:</strong> Forms prepared carefully with appointment guidance where needed.</li>
  <li><strong>Application package:</strong> Print-ready pack so you know exactly what to carry.</li>
  <li><strong>Status updates:</strong> Tracking support via email and WhatsApp while processing continues.</li>
</ul>

<h2>OCI Card Timeline in India: Step-by-Step Guide</h2>
<p>A common approach is to plan both stay compliance and OCI filing well before any tourist/e-visa window ends. Below is an illustrative timeline pattern (actual timing varies by FRRO / mission workload and document quality).</p>

<h3>Illustrative e-Visa / stay window planning</h3>
<table>
  <thead>
    <tr><th>Step</th><th>Description</th><th>Notes</th></tr>
  </thead>
  <tbody>
    <tr><td>Day 1</td><td>Enter / apply within rules of your current visa type</td><td>Keep digital copies of passport + visa</td></tr>
    <tr><td>Day 120–135</td><td>Start gathering OCI + any extension documents</td><td>Passport, origin proof, photos, address proof</td></tr>
    <tr><td>Around Day 150</td><td>File required FRRO / portal steps if extending stay</td><td>Follow current FRRO guidance for your city</td></tr>
    <tr><td>Day 151–180</td><td>Await approvals / acknowledgements</td><td>Respond quickly to any query emails</td></tr>
  </tbody>
</table>

<h3>Illustrative OCI processing stages</h3>
<table>
  <thead>
    <tr><th>Stage</th><th>What typically happens</th></tr>
  </thead>
  <tbody>
    <tr><td>Eligibility &amp; docs</td><td>Confirm eligibility and collect clear, complete documents</td></tr>
    <tr><td>Online filing</td><td>Complete OCI form and upload supporting files</td></tr>
    <tr><td>Biometrics / submission</td><td>Appointment or centre submission as applicable</td></tr>
    <tr><td>Government review</td><td>Scrutiny by authorities; timelines vary (often several weeks)</td></tr>
    <tr><td>Dispatch / collection</td><td>Card couriered or collected per your application choice</td></tr>
  </tbody>
</table>
<p>Always ensure documents are legible and complete — errors are a common cause of delay or rejection.</p>

<h2>Final Thoughts</h2>
<p>Once you have an OCI card, travel and stay planning for India becomes far simpler for most overseas families. If you are evaluating OCI after entering on a temporary visa, get the eligibility path and document checklist right first. FlyOCI can help with document audit, form preparation, and clear next steps so you avoid guesswork.</p>
""".strip()

FAQS = [
    {
        "question": "How long does it take to get an OCI card from India?",
        "answer": "Timelines vary by case and workload. Many applicants see several weeks from registration to card dispatch, but additional document requests can extend this.",
    },
    {
        "question": "Can I enter India on an e-visa and apply for OCI while in the country?",
        "answer": "Rules depend on your visa category and current FRRO / MHA guidance. Many temporary visas are not simply convertible; you may need a specific visa path before OCI filing in India. Get case-specific advice before relying on this route.",
    },
    {
        "question": "What are the limits of staying on an e-visa?",
        "answer": "E-visas usually have fixed stay limits and are typically non-extendable / non-convertible. Plan renewals or alternative categories before expiry and follow FRRO requirements where applicable.",
    },
    {
        "question": "What documents are commonly needed for OCI?",
        "answer": "Typical packs include foreign passport, proof of Indian origin (such as cancelled Indian passport / surrender evidence), photos, address proof, and payment receipts — plus any extras requested for your profile.",
    },
]


class Command(BaseCommand):
    help = "Seed a sample FlyOCI blog post (OCI timeline style)"

    def handle(self, *args, **options):
        cat, _ = BlogCategory.objects.get_or_create(
            slug="oci-overseas-citizenship",
            defaults={
                "name": "OCI & Overseas Citizenship",
                "description": "Guides on OCI eligibility, timelines, and document prep.",
                "display_order": 1,
                "is_active": True,
            },
        )
        post, created = BlogPost.objects.update_or_create(
            slug="oci-card-timeline-with-indian-e-visa-extension",
            defaults={
                "title": "OCI Card Timeline with Indian e-Visa Extension",
                "category": cat,
                "excerpt": (
                    "A practical walkthrough of entering India on an e-visa, understanding temporary visa limits, "
                    "and planning an OCI card timeline — with checklists and illustrative stages."
                ),
                "content": SAMPLE_HTML,
                "featured_image_url": (
                    "https://images.unsplash.com/photo-1524492412937-b28074a5d7da"
                    "?auto=format&fit=crop&w=1600&q=80"
                ),
                "author_name": "FlyOCI Editorial",
                "author_title": "Consular & OCI Services Expert",
                "author_bio": (
                    "FlyOCI helps UK and US families with OCI, e-Visa, passport, and document audit support — "
                    "clear checklists, expert review, and structured next steps."
                ),
                "read_time_minutes": 9,
                "faqs": FAQS,
                "cta_title": "Get expert help for your OCI card",
                "cta_body": "Have questions? Our specialists guide you through documents and filing steps — no confusion.",
                "cta_button_text": "Start document audit",
                "cta_button_url": "/document-audit",
                "meta_title": "OCI Card Timeline with Indian e-Visa Extension | FlyOCI",
                "meta_description": (
                    "Learn an illustrative OCI card timeline alongside Indian e-visa stay limits, document prep, "
                    "and how expert support reduces rejection risk."
                ),
                "is_published": True,
                "show_on_homepage": True,
                "display_order": 1,
                "published_at": timezone.now(),
            },
        )
        # Ensure a couple more categories for the admin UI
        for name, slug, order in [
            ("Passport & Consular Services", "passport-consular", 2),
            ("Visa & Immigration Guides", "visa-immigration", 3),
        ]:
            BlogCategory.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "display_order": order, "is_active": True},
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if created else 'Updated'} blog post: /blog/{post.slug}/ (homepage={post.show_on_homepage})"
            )
        )
