import io
import json
from flask import Blueprint, Response, render_template, request

pages_bp = Blueprint('pages', __name__)


def _seo_ctx(title, desc, path, faq=None):
    base = request.url_root.rstrip('/')
    return {
        "page_title": title,
        "meta_description": desc,
        "canonical_url": f"{base}{path}",
        "og_image_url": f"{base}/og-image.png",
        "faq_json_ld": json.dumps(faq) if faq else None,
    }


@pages_bp.route('/room/<room_id>')
def room_page(room_id):
    return render_template('index.html', initial_room_id=room_id.strip().upper())


@pages_bp.route('/browse')
def browse_rooms_page():
    return render_template('browse.html')


@pages_bp.route('/how-to-play')
def how_to_play_page():
    faq = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": "Is this IPL auction simulator free?", "acceptedAnswer": {"@type": "Answer", "text": "Yes, 100% free with no real money."}},
            {"@type": "Question", "name": "Can I play solo vs AI or with friends?", "acceptedAnswer": {"@type": "Answer", "text": "Both! Play solo against 9 AI teams or host a public/private room."}},
        ],
    }
    return render_template(
        'how_to_play.html',
        **_seo_ctx("How to Play IPL Auction Simulator", "Step-by-step guide to bidding, retentions, RTM cards, squads, and knockout ratings.", "/how-to-play", faq=faq),
    )


@pages_bp.route('/ipl-auction-vs-ai')
def vs_ai_page():
    return render_template(
        'vs_ai.html',
        **_seo_ctx("IPL Auction vs AI", "Draft your IPL squad solo against 9 smart AI franchise personalities.", "/ipl-auction-vs-ai"),
    )


@pages_bp.route('/legends-league')
def legends_league_page():
    return render_template(
        'legends_league.html',
        **_seo_ctx("Legends League Auction", "Bid for IPL greats from 2008 to 2026 with 15 current and past franchises.", "/legends-league"),
    )


@pages_bp.route('/og-image.png')
def og_image_png():
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (1200, 630), color=(6, 26, 77))
    draw = ImageDraw.Draw(img)
    draw.rectangle([48, 48, 1152, 582], outline=(245, 158, 11), width=4)
    draw.text((90, 220), "IPL Auction — Cricket Auction Simulator", fill=(255, 255, 255))
    draw.text((90, 290), "Mini 2027 · Mega Retain · Mega Fresh · Live Multiplayer & AI", fill=(251, 191, 36))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return Response(buf.getvalue(), mimetype='image/png')


@pages_bp.route('/robots.txt')
def robots_txt():
    base = request.url_root.rstrip('/')
    return Response(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n", mimetype='text/plain')


@pages_bp.route('/sitemap.xml')
def sitemap_xml():
    base = request.url_root.rstrip('/')
    urls = ['/', '/browse', '/how-to-play', '/ipl-auction-vs-ai', '/legends-league']
    body = "".join(f"<url><loc>{base}{u}</loc></url>" for u in urls)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>', mimetype='application/xml')
