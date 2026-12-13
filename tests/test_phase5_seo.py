import app as A


def test_seo_pages_and_meta_tags():
    c = A.app.test_client()
    for path in ["/how-to-play", "/ipl-auction-vs-ai", "/legends-league"]:
        r = c.get(path)
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert "<title>" in html
        assert 'name="description"' in html
        assert 'rel="canonical"' in html
        assert 'property="og:title"' in html
        assert 'name="twitter:card"' in html
        if path == "/how-to-play":
            assert "application/ld+json" in html


def test_og_image_robots_and_sitemap():
    c = A.app.test_client()
    og = c.get("/og-image.png")
    assert og.status_code == 200 and og.mimetype == "image/png"
    assert og.data[:8] == b"\x89PNG\r\n\x1a\n"

    rob = c.get("/robots.txt")
    assert rob.status_code == 200 and "Sitemap:" in rob.get_data(as_text=True)

    sm = c.get("/sitemap.xml")
    assert sm.status_code == 200 and "/how-to-play" in sm.get_data(as_text=True)
