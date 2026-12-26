/* Map layer: full SF food-business universe + lineage pins.
   Quiet dots (thousands) render as one GeoJSON circle layer; lineaged venues
   get interactive HTML pins (orange), Michelin-starred ones champagne. */
(function () {
  const TOKEN = window.MAPBOX_TOKEN;
  const el = document.getElementById('map');
  if (!TOKEN || !el) {
    if (el) el.remove();
    // explorer.html listens for this: with no token the mobile Map button
    // would only open an empty stage, so it drops the switcher
    if (window.__bfMapUnavailable) window.__bfMapUnavailable();
    return;
  }

  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = 'https://api.mapbox.com/mapbox-gl-js/v3.9.0/mapbox-gl.css';
  document.head.appendChild(css);
  const js = document.createElement('script');
  js.src = 'https://api.mapbox.com/mapbox-gl-js/v3.9.0/mapbox-gl.js';
  js.onload = init;
  // CDN unreachable is the same dead end: no canvas ever appears, so kill
  // the Map button too
  js.onerror = () => { if (window.__bfMapUnavailable) window.__bfMapUnavailable(); };
  document.head.appendChild(js);

  const SF = [-122.433, 37.78];
  // camera moves are motion too: jump instead of flying under reduced motion
  const REDUCE_MOTION = !!(window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  function init() {
    mapboxgl.accessToken = TOKEN;
    let map;
    try {
      map = new mapboxgl.Map({
        container: 'map',
        style: 'mapbox://styles/mapbox/dark-v11',
        center: SF, zoom: 12.0, attributionControl: false,
      });
    } catch (e) {
      // No WebGL (old GPU, locked-down browser): the constructor throws and
      // the stage would stay an empty dark panel. Same dead end as no token.
      console.warn('map unavailable', e);
      el.remove();
      if (window.__bfMapUnavailable) window.__bfMapUnavailable();
      return;
    }
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), 'top-right');
    map.on('error', e => console.warn('map error', e && e.error));
    /* Mobile view switch hooks: the map initializes while its container is
       display:none (List is the default mobile view), so a 0×0 canvas needs
       resize() when Map view reveals it — and a camera animation mid-flight
       must stop when List view hides it again. */
    window.__bfMapResize = () => map.resize();
    window.__bfMapStop = () => map.stop();

    // Pin clicks are a selection, not just a popup: each click claims the
    // rail immediately, in click order, and a slower earlier click can
    // neither open a stale popup over the newer selection nor start a
    // newer search that replaces it (the explorer's own lastFetch guard
    // settles races between the picks themselves).
    let lastPinClick = 0;
    async function openPop(v) {
      const mine = ++lastPinClick;
      // select before waiting: the reader's latest click owns the rail and
      // the URL the moment it happens
      if (window.pick) window.pick(v.lineage_name || v.name);
      let hits = [];
      try {
        const r = await fetch('/api/search?q=' + encodeURIComponent(v.lineage_name || v.name));
        const d = await r.json();
        hits = d.lineage || [];
      } catch (e) { /* popup still opens */ }
      if (mine !== lastPinClick) return;  // a newer click superseded this popup
      const el = document.createElement('div');
      el.className = 'mappop';
      const chefs = new Set(hits.map(h => h.person).filter(Boolean));
      const badge = v.michelin ? '<div class="badge">★ Michelin starred</div>' : '';
      // "H26 - RESTAURANT OVER 2,000 SQFT" is permit-department noise; the
      // venue word itself is all a reader needs to know what this dot is
      const kind = v.permit_type ? (v.permit_type.match(/RESTAURANT|MARKET|BAKERY|CAFE|BAR|TAVERN|FOOD PREP|KITCHEN|CATERER|WHOLESALE|COMMISSARY|VENDOR|MERCANTILE|RETAIL/i) || [])[0] : null;
      el.innerHTML = `
        <div class="t">${esc(v.name)}</div>${badge}
        <div class="m">${hits.length ? hits.length + ' cited move' + (hits.length===1?'':'s') + (chefs.size ? ' · ' + chefs.size + ' chef' + (chefs.size===1?'':'s') + ' in the graph' : '') : esc((kind ? kind.charAt(0) + kind.slice(1).toLowerCase() : null) || v.permit_type || 'permitted food business')}${v.neighborhood ? ' · ' + esc(v.neighborhood) : ''}</div>
        <div class="links"></div>`;
      const links = el.querySelector('.links');
      if (v.website) {
        const a = document.createElement('a');
        a.href = v.website; a.target = '_blank'; a.rel = 'noopener';
        a.textContent = 'Website';
        links.appendChild(a);
      }
      // Only verified pages for THIS venue (scripts/build_venue_booking.py).
      // A Resy city search was shown for every dot before, which booked
      // nothing and often listed other restaurants.
      const PLATFORMS = [['resy', 'Resy'], ['opentable', 'OpenTable'], ['tock', 'Tock']];
      for (const [key, label] of PLATFORMS) {
        const url = v.booking && v.booking[key];
        if (!url) continue;
        const res = document.createElement('a');
        res.href = url; res.target = '_blank'; res.rel = 'noopener'; res.className = 'res';
        res.textContent = 'Book on ' + label;
        links.appendChild(res);
      }
      // The trace control is offered for every restaurant, not only the
      // lineaged ones: with no cited moves it opens the venue's own card
      // (name, star, verified booking) instead.
      {
        const tr = document.createElement('a');
        tr.href = '/explorer?q=' + encodeURIComponent(v.lineage_name || v.name);
        tr.className = 'trace';
        tr.textContent = hits.length ? 'Trace lineage' : 'Open its card';
        tr.onclick = ev => { ev.preventDefault(); if (window.pick) window.pick(v.lineage_name || v.name); };
        links.appendChild(tr);
      }
      new mapboxgl.Popup({ offset: 14, maxWidth: '300px' })
        .setLngLat([v.lng, v.lat]).setDOMContent(el).addTo(map);
    }

    map.on('load', async () => {
      // ── universe layer: every permitted food business as a quiet dot ──
      // Shares the roster's /api/venues fetch: await the in-flight promise if
      // one exists (the ~1MB payload downloads once, even when the map loads
      // mid-fetch); fall back to a direct fetch when this page never started
      // one (landing-embedded use).
      let all = [];
      try {
        if (Array.isArray(window.__bfVenues)) {
          all = window.__bfVenues.filter(v => typeof v.lat === 'number');
        } else {
          const p = window.__bfVenuesPromise ||
                    (window.__bfVenuesPromise = fetch('/api/venues').then(r => r.json()));
          const vd = await p;
          all = (vd.venues || []).filter(v => typeof v.lat === 'number');
        }
      } catch (e) { /* map still loads empty */ }

      const special = all.filter(v => v.lineaged || v.michelin);
      const quiet = all.filter(v => !v.lineaged && !v.michelin);

      // one source+layer for the thousands of quiet dots (cheap, one GPU layer)
      map.addSource('quiet', {
        type: 'geojson', data: { type: 'FeatureCollection', features: quiet.map(v => ({
          type: 'Feature', geometry: { type: 'Point', coordinates: [v.lng, v.lat] },
          properties: { name: v.name }
        })) } });
      map.addLayer({
        id: 'quiet-dots', type: 'circle', source: 'quiet',
        paint: {
          'circle-radius': 3, 'circle-color': 'rgba(239,230,211,.22)',
          'circle-stroke-color': 'rgba(239,230,211,.10)', 'circle-stroke-width': 1,
        },
      });
      // hover a quiet dot → name tooltip; tap does the same on touch screens
      const tip = new mapboxgl.Popup({ closeButton: false, offset: 8, maxWidth: '200px' });
      map.on('mousemove', 'quiet-dots', e => {
        map.getCanvas().style.cursor = 'pointer';
        const f = e.features && e.features[0];
        if (f) tip.setLngLat(e.lngLat).setHTML(
          '<div class="quiettip">' + esc(f.properties.name) + '</div>').addTo(map);
      });
      map.on('mouseleave', 'quiet-dots', () => {
        map.getCanvas().style.cursor = ''; tip.remove();
      });
      map.on('click', 'quiet-dots', e => {
        const f = e.features && e.features[0];
        if (f) tip.setLngLat(e.lngLat).setHTML(
          '<div class="quiettip">' + esc(f.properties.name) + '</div>').addTo(map);
      });
      // tap anywhere else on the map closes a touch-opened tooltip
      map.on('click', e => {
        const pts = map.queryRenderedFeatures(e.point, { layers: ['quiet-dots'] });
        if (!pts.length) tip.remove();
      });

      // ── lineage + michelin pins (interactive HTML markers) ──
      const markers = [];
      special.forEach(v => {
        const pin = document.createElement('div');
        const label = v.name + (v.michelin ? ', Michelin starred' : '') + (v.lineaged ? ', cited lineage' : '');
        pin.className = 'pin' + (v.michelin ? ' star' : '');
        pin.title = label;
        pin.setAttribute('role', 'button');
        pin.setAttribute('aria-label', label);
        pin.tabIndex = 0;
        pin.innerHTML = '<div class="d" aria-hidden="true"></div>';
        const activate = () => openPop(v);
        pin.addEventListener('click', activate);
        pin.addEventListener('keydown', ev => {
          if(ev.key === 'Enter' || ev.key === ' '){ ev.preventDefault(); activate(); }
        });
        const marker = new mapboxgl.Marker({ element: pin }).setLngLat([v.lng, v.lat]).addTo(map);
        markers.push({ v: v, marker: marker });
      });

      // ── neighborhood focus ──────────────────────────────────────────
      // The citywide map is 4,700 venues; on a phone that is a smear. A
      // neighborhood picker filters quiet dots and pins to one hood and
      // fits its bounds, and at city zoom the quiet dots stay hidden so
      // only the 598 lineage/star pins remain until the reader zooms in.
      const hoodpick = document.getElementById('hoodpick');
      const hoodbar = document.getElementById('hoodbar');
      const hoodCounts = {};
      all.forEach(v => {
        if (v.neighborhood) hoodCounts[v.neighborhood] = (hoodCounts[v.neighborhood] || 0) + 1;
      });
      let currentHood = 'all';
      function inHood(v) { return currentHood === 'all' || v.neighborhood === currentHood; }
      function syncQuiet() {
        if (!map.getLayer('quiet-dots')) return;
        const show = currentHood !== 'all' || map.getZoom() >= 13.2;
        map.setLayoutProperty('quiet-dots', 'visibility', show ? 'visible' : 'none');
      }
      function syncMarkers() {
        markers.forEach(m => {
          const inH = inHood(m.v);
          // at the citywide view keep only the Michelin stars; lineage pins
          // appear as the reader zooms in or picks a neighborhood
          const detail = currentHood !== 'all' || map.getZoom() >= 12.6 || m.v.michelin;
          m.marker.getElement().style.display = (inH && detail) ? '' : 'none';
        });
      }
      function syncAll() { syncQuiet(); syncMarkers(); }
      function applyHood(hood) {
        currentHood = hood || 'all';
        if (map.getSource('quiet')) {
          map.getSource('quiet').setData({ type: 'FeatureCollection',
            features: quiet.filter(inHood).map(v => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [v.lng, v.lat] },
              properties: { name: v.name } })) });
        }
        syncAll();
        if (currentHood === 'all') {
          map.easeTo({ center: SF, zoom: 12.0, duration: REDUCE_MOTION ? 0 : 600 });
          return;
        }
        const vs = all.filter(inHood);
        if (!vs.length) return;
        let w = Infinity, e = -Infinity, s = Infinity, n = -Infinity;
        vs.forEach(v => {
          w = Math.min(w, v.lng); e = Math.max(e, v.lng);
          s = Math.min(s, v.lat); n = Math.max(n, v.lat);
        });
        map.fitBounds([[w, s], [e, n]], {
          padding: 48, maxZoom: 15, duration: REDUCE_MOTION ? 0 : 600 });
      }
      if (hoodpick && hoodbar) {
        const opts = Object.keys(hoodCounts).sort((a, b) =>
          hoodCounts[b] - hoodCounts[a] || a.localeCompare(b));
        const allOpt = document.createElement('option');
        allOpt.value = 'all';
        allOpt.textContent = 'All San Francisco · ' + all.length;
        hoodpick.appendChild(allOpt);
        opts.forEach(name => {
          const o = document.createElement('option');
          o.value = name;
          o.textContent = name + ' · ' + hoodCounts[name];
          hoodpick.appendChild(o);
        });
        hoodpick.addEventListener('change', () => applyHood(hoodpick.value));
        hoodbar.hidden = false;
      }
      map.on('zoom', syncAll);
      syncAll();

      window.__bfHighlight = name => {
        document.querySelectorAll('.pin.active').forEach(p => p.classList.remove('active'));
        const nl = name.toLowerCase();
        const hit = special.find(v => v.name.toLowerCase() === nl) ||
                    special.find(v => (v.lineage_name || '').toLowerCase() === nl) ||
                    special.find(v => v.name.toLowerCase().startsWith(nl));
        if (hit) {
          const pinEls = document.querySelectorAll('.pin');
          // markers were added in special order; find by index
          const idx = special.indexOf(hit);
          if (pinEls[idx]) {
            pinEls[idx].classList.add('active');
            map.easeTo({ center: [hit.lng, hit.lat], zoom: Math.max(map.getZoom(), 13.5), duration: REDUCE_MOTION ? 0 : 600 });
          }
        }
      };
      // a pick that ran before the map finished loading kept its highlight
      // here; flush it now that the pins exist
      if (window.__bfPendingHighlight) {
        const pending = window.__bfPendingHighlight;
        window.__bfPendingHighlight = null;
        window.__bfHighlight(pending);
      }
    });
  }

  function esc(s){ return (s||'').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
})();
