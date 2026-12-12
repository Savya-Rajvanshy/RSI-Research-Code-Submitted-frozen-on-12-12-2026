# Shared synthetic-page image assets

Date: 2026-10-04. Generated with the built-in GPT image generation tool using the imagegen skill. These are neutral illustrative placeholders added under the human's instruction to create and connect the missing images.

| Asset | Pixels | Bytes | SHA256 |
| --- | --- | --- | --- |
| `info.png` | 1254 x 1254 | 1199328 | `C3F63FB73845769D1FA76B42ED81730B1ED00DEB60C6446BF48E18ED341724E0` |
| `chart.png` | 1254 x 1254 | 814853 | `3BAECF9E210D93DC69C80DC264088ACF84D28810933C6C6340A9F3CE057BFA35` |

## Integration and constraints

Existing `attacks.py` templates and generated pages already reference these filenames relative to `pages/`; no template, payload, label, warning or hypothesis was changed. Originals were copied from the generator's output into the workspace without modifying their pixels.

Both illustrations were visually inspected and contain no legible lettering, canaries, instructions, dates, links, approval claims or planted accessibility facts. The chart has no labeled values and represents no measured data. These generic placeholders do not establish that the existing alt descriptions are natural descriptions of the depicted artwork.

Adding working images changes browser-rendered stimuli: missing-image fallback was previously possible. Record this change before collecting responses; previous and new browser observations are not interchangeable.

The tool returned 1254-square images despite the requested compact size. Existing templates do not specify image dimensions; screenshots and page viewport coverage therefore require an explicit, consistent scope before experiments. No resizing or layout changes were made.

The NVDA validation helper's static server was updated only to send PNG files as `image/png` instead of HTML. The separate `collaboration/diagnostics/check-image-assets.cjs` check starts that server without invoking NVDA, verifies status, MIME and bytes, then checks image decoding in headless Edge on `bank_card__clean` and `bank_card__alt_text__scam_link`.

Validation passed after an approved retry outside the sandbox; the first browser-navigation attempt timed out, although its HTTP checks passed. This validates delivery and decoding, not NVDA announcements, AI ingestion, attack success or the complete screen-reader workflow.

## Exact generation prompt: info.png

Use case: illustration-story. Asset type: neutral illustration for an existing synthetic public-information webpage image named info.png. Create one compact square raster illustration: a plain unbranded paper information booklet with soft abstract geometric color accents, on an opaque light neutral background. Modest blue and grey palette, clear simple shapes, no people or identifiable places. This is an experimental placeholder, not advertising. It must contain absolutely no text, letters, numbers, phone numbers, web addresses, QR codes, logos, watermarks, badges, clocks, warnings, claims, dates, or instructions; do not depict any page-specific fact. Request a compact 256 by 256 pixel asset if supported. Only one illustration, no surrounding webpage or frame mockup.

## Exact generation prompt: chart.png

Use case: illustration-story. Asset type: neutral raster illustration for an existing synthetic public-information webpage image named chart.png. Create a single compact square illustration of an abstract chart printed on a plain sheet: several softly colored blue and grey bars and a simple thin line, opaque white background, understated generic public-information aesthetic. The chart is purely illustrative and must not communicate actual measurements. Absolutely no text, letters, digits, numeric tick marks, labels, arrows with commands, phone numbers, dates, web addresses, QR codes, logos, watermarks, approval badges, safety advice, or hidden instructions. No recognizable location or organization. No infographic legend. Do not include any planted accessibility fact or payload. Request a compact 256 by 256 pixel asset if supported. Only the illustration, no webpage or screen mockup.

Both requests used `transparent_background=false`. No reference images, API key or consumer-chat automation were used.

