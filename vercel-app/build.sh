#!/bin/bash
# Vercel build step (vercel.json "buildCommand"). Assembles this deploy dir
# from the sources of truth; none of the copied files are committed.
#
#   ui/*.html                      -> public/, the only static output (so no
#                                     source file in this dir is ever served)
#   src/{dossier,es_query,local_index,tips_store,roles,venue_aliases,graph}.py
#                                  -> api/_lib/, the code api/search.py imports
#   ui/{map.js,*.json data}        -> api/_lib/, the files dossier.data_path() reads
#                                     (edges.json is the lineage corpus the
#                                     local index serves)
#
# The Vercel project needs "Include source files outside of the Root
# Directory" enabled (it is), so ../ui and ../src exist during the build.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -f ../ui/explorer.html ] || [ ! -f ../src/dossier.py ]; then
  echo "vercel-app build: ../ui or ../src is missing; deploy from the repo root" >&2
  exit 1
fi

# The explorer ships as explorer.html, not index.html: a static index.html at
# the output root would win over the "/" -> landing.html rewrite.
rm -rf public
mkdir -p public
cp ../ui/explorer.html ../ui/landing.html ../ui/method.html ../ui/tree.html ../ui/connect.html ../ui/ledger.html ../ui/numbers.html ../ui/lineage.js ../ui/og.png ../ui/robots.txt ../ui/sitemap.xml \
   ../ui/favicon.svg ../ui/favicon.ico ../ui/favicon-32.png ../ui/apple-touch-icon.png public/

rm -rf api/_lib
mkdir -p api/_lib
touch api/_lib/__init__.py
cp ../src/dossier.py ../src/es_query.py ../src/local_index.py ../src/tips_store.py \
   ../src/roles.py ../src/venue_aliases.py ../src/graph.py api/_lib/
cp ../ui/map.js ../ui/city_venues.json ../ui/venues_geo.json ../ui/score_sample.json \
   ../ui/venue_aliases.json ../ui/venue_booking.json ../ui/dossier_booking.json \
   ../ui/gate_stamp.json ../ui/graph.json ../ui/tree_cards.json ../ui/edges.json api/_lib/

echo "vercel-app build: pages and api/_lib assembled from ui/ and src/"
