# OpenAI-compatible server profile

Status: design and baseline investigation on `feat/cloud-server`.

## Scope

Support a configurable OpenAI-compatible image server through the shared cloud backend, available to PhotoCraft on macOS and other editor integrations. Keep PhotoCraft result-import and history changes out of this feature.

The existing `openai` provider is the foundation. Do not introduce another provider just for a hostname or duplicate the existing image request code.

## Agreed image-edit contract

- POST multipart form data to `/images/edits`, relative to the configured API base URL.
- Send the source PNG in `image` and a separate RGBA PNG in `mask`.
- Mask alpha 0 marks editable pixels; alpha 255 marks preserved pixels.
- Source image and mask have identical dimensions after preprocessing.
- Preserve selection feathering through the existing preprocessing and compositing path; establish its exact behavior in tests.
- Do not use grayscale white-edit masks, omit the mask, cut holes into the source, or retry with another encoding.
- Create uses `/images/generations` with no mask.
- Preserve local compositing outside the original selection.

## Verified baseline

The existing shared implementation is in `gimp-openfill/openfill/backends/cloud.py`. It already constructs multipart OpenAI edit requests with separate `image` and `mask` parts. `tests/test_cloud.py::test_openai_compatible_edit_sends_a_real_mask` decodes the uploaded PNGs and checks dimensions and transparent/opaque mask pixels.

Baseline command:

```sh
PYTHONPATH=gimp-openfill python3 -m unittest discover -s tests -p test_cloud.py
```

Result: 84 tests run, 3 skipped, remaining tests pass on the current macOS checkout.

The default Python invocation needs `PYTHONPATH=gimp-openfill`; the checkout's current working directory alone does not expose the package.

`ymarch` resolves to `100.64.235.68`. The existing `_local_ip` predicate does not include the shared address range `100.64.0.0/10`. This is an address-policy compatibility issue independent of mask semantics. Server authentication, response format and mask interpretation have not yet been verified in this checkout.

## Configuration design

Reuse provider, base URL, model and timeout settings. Add settings only for verified missing capabilities:

- Explicit API-key or unauthenticated operation for OpenAI-compatible private servers. Keep API-key authentication as the default; preserve key destination binding and omit Authorization entirely in unauthenticated mode.
- Address policy must handle the intended Tailscale deployment without a hostname exception or a blanket public-HTTP allowance. Document that an address range alone does not prove transport encryption. Test all resolved addresses, mixed results, redirects and proxy behavior.
- Keep a single OpenAI mask convention. No mask-format selector in this feature.

Expose supported settings consistently through persisted configuration, backend construction, PhotoCraft settings validation and UI. Avoid a backend-only option that the UI cannot save.

## Response and request lifecycle

Standard OpenAI inline image responses are the baseline. An asynchronous job protocol is an extension, not something implied by OpenAI compatibility. Inspect the deployed server's contract before designing an adapter or settings for it.

- Never resubmit a generation automatically after an uncertain connection failure.
- Poll only a known job; enforce an overall deadline and cancellation checks.
- Do not claim remote cancellation unless the server confirms support and acceptance.
- Bind authenticated status requests to the configured service. Do not forward credentials to image URLs or arbitrary job URLs.
- Preserve existing redirect refusal, response-size limits, image decoding limits and secret redaction.
- Connection checks remain read-only and upload no image.

## Investigation before implementation

1. Read current server handlers and obtain read-only health/model responses through a direct local-network client.
2. Record actual edits/generation parameters, authentication requirements and response schemas. Distinguish synchronous OpenAI behavior from job extensions.
3. Trace the server's decoding of mask alpha into its internal edit mask. A server convention mismatch must be corrected at its OpenAI endpoint rather than by changing this client's wire convention.
4. Capture a synthetic, non-sensitive request fixture with an obvious selected region and inspect the received mask. Use the same fixture to test dimensions, alpha and source pixels.
5. Verify generation separately from PhotoCraft import so import failures cannot be mistaken for server failures.

## Reviewable implementation sequence

1. Baseline contract and regression tests for separate transparent-edit masks, including feathered pixels and padding.
2. Explicit authentication configuration across backend, persistence and UI, with migration tests preserving existing defaults.
3. Narrow network-address policy support, with DNS and credential-handling tests.
4. Add an asynchronous adapter only if required by the verified server contract; test completion, failure, cancellation, deadlines, malformed and cross-origin status URLs, and single submission.
5. Synthetic live server validation, followed by a macOS PhotoCraft smoke test from the source build.

## Acceptance criteria

- Existing OpenAI/OpenRouter/Gemini behavior and old configuration remain compatible.
- OpenAI edits always include the original source and separate transparent-edit mask, with exact pixel-level assertions on the uploaded files.
- Check contacts only the chosen server and creates no job.
- Authentication is explicit and credentials remain destination-bound.
- A failed or uncertain generation never triggers an alternate encoding, provider switch or automatic second submission.
- A synthetic live edit changes the selected region; pixels outside it remain protected by local compositing.
- Live outcomes and limitations are recorded separately from stand-in test results.
