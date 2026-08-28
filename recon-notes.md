# Recon Notes — WeebCentral (2026-08-27)

Live HTML sampled via `curl` with a desktop Chrome User-Agent. All endpoints returned HTTP 200 with no challenge page.

## Endpoints probed

| Path | Method | Returns | Notes |
|------|--------|---------|-------|
| `/search/data` | GET | `text/html` | Returns a fragment of `<article>` cards. ~36 KB for 3 results. |
| `/series/{id}/{slug}` | GET | `text/html` | Full series page. ~78 KB. |
| `/series/{id}/full-chapter-list` | GET | `text/html` | Flat list of chapter rows. ~374 KB for ~200 chapters. |

## Search response structure

```text
<article class="bg-base-300 flex gap-4 p-4">
  <section>
    <a href="https://weebcentral.com/series/{ID}/{SLUG}">
      <picture>...<img src="https://temp.compsci88.com/cover/fallback/{ID}.jpg" alt="{Title} cover"></picture>
      <div class="... bg-linear-to-r ...">
        <div class="text-ellipsis truncate text-white ...">{Title}</div>
      </div>
      <span data-tip="{Type}">        ... badge svg ...</span>
      <span data-tip="Official Translation"> ... </span>
      <span data-tip="Anime Adaptation">    ... </span>
    </a>
  </section>
</article>
```

### Search fields extractable per card
- `id` — from URL path segment 3 (`/series/{ID}/{SLUG}`)
- `slug` — from URL path segment 4
- `url` — full canonical URL from `<a href>`
- `title` — `<img alt>` minus trailing ` cover`, or the `text-ellipsis truncate` div text
- `cover` — `<img src>` (use the fallback `.jpg` URL)
- `type` — `<span data-tip>` first value (e.g. `Manhwa`, `Manga`, `Manhua`, `OEL`)
- `official_translation` — true iff a `data-tip="Official Translation"` element exists
- `anime_adaptation` — true iff a `data-tip="Anime Adaptation"` element exists

## Series page structure

Title: `<h1>{Title}</h1>` (first match wins).

Metadata lives inside an unordered list of `<li>` rows, each shaped like:

```html
<li>
  <strong>{Label}</strong>
  <!-- value(s): either plain text, multiple <a> links, or a mix -->
</li>
```

Labels observed on the Solo Leveling page:

| Label | Value shape | Type |
|-------|-------------|------|
| `Author(s)` | one or more `<a>` author links | list[str] |
| `Tags(s)` | one or more `<a>` tag links | list[str] |
| `Type` | single `<a>` text (`Manga` / `Manhwa` / `Manhua` / `OEL`) | enum |
| `Status` | single `<a>` text (`Ongoing` / `Complete` / `Hiatus` / `Canceled`) | enum |
| `Released` | plain text year | int (nullable) |
| `Official Translation` | `Yes` / `No` | bool |
| `Anime Adaptation` | `Yes` / `No` | bool |
| `Adult Content` | `Yes` / `No` | bool |
| `Description` | long plain text following the `<strong>` | str |
| `Associated Name(s)` | plain text, comma- or newline-separated | list[str] |
| `Related Series(s)` | `<a>` links; relation type appears as trailing `(Relation)` in the link text | list[{title, id, slug, url, relation}] |

Cover: `<img alt="{Title} cover" src="https://temp.compsci88.com/cover/fallback/{ID}.jpg">`.

Recommendations section: a `<section>` whose `<h2>` reads `Recommendations`, containing a list of `<a href="/series/{ID}/{slug}">` links.

## Chapter list structure

Each chapter row is a top-level `<div class="flex items-center">`:

```html
<div class="flex items-center" x-data="{...}">
  <a href="/chapters/{chapter_id}" class="hover:bg-base-300 flex-1 flex items-center p-2">
    <span class="me-2">
      <img src="/static/images/chapter-badge-official.svg" alt="" ...>  <!-- optional -->
    </span>
    <span class="grow flex items-center gap-2">
      <span>Chapter 200</span>
      ...
    </span>
    <time class="text-datetime opacity-50" datetime="2024-09-07T17:04:15.717Z">2024-09-07T17:04:15.717343Z</time>
  </a>
</div>
```

Chapter fields:
- `id` — last path segment of `<a href>` (the canonical chapter ID)
- `url` — `https://weebcentral.com/chapters/{id}`
- `title` — text of the inner `<span>` (e.g. `Chapter 200`, `Chapter 12.5`, `Chapter 200: Epilogue`)
- `number` — parsed from the title text via regex; null if no number is found
- `published_at` — `<time datetime="...">` ISO-8601 string (preserve exactly)
- `official` — true iff `chapter-badge-official.svg` is present

Chapters arrive newest-first by default; the API should preserve upstream ordering.

## Anti-bot

No `403`/challenge page encountered on this run, but `cf-`-style headers were present in the response. Treat upstream blocking as a permanent operational risk; never block startup on it.

## URL building rules

- Series canonical URL: `https://weebcentral.com/series/{id}/{slug}`
- Chapter canonical URL: `https://weebcentral.com/chapters/{chapter_id}`
- Always build from `{id}` + optional `{slug}`; never accept client-provided URLs.

## Parser versioning note

Bump `PARSER_VERSION` (currently `1.0.0`) whenever a selector in this document changes upstream.
