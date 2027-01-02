# Explainer Shorts

The explainer pipeline renders scripted vertical Shorts. It is disabled by
default; set `EXPLAINER_ENABLED=true` to enable it.

## Kokoro voice files

Relative `explainer_kokoro_model_path` and `explainer_kokoro_voices_path`
values are resolved against `explainer_base_dir`. The default files are
`voices/kokoro-v1.0.onnx` and `voices/voices-v1.0.bin`.

In an editable install, `explainer_base_dir` defaults to the repository root.
**For non-editable installs, `explainer_base_dir` must be set** with the
`EXPLAINER_BASE_DIR` environment variable to the directory containing these
voice files. Otherwise the default points outside the source repository, and
relative model and voice paths will not resolve correctly. Absolute model and
voice paths are used as given.

## Caption alignment

Whisper timings are kept when at least 60% of the words match the script
(including close misspellings) and the recognized words span at least 60% of
the audio. Otherwise, the script words are spread across the entire audio in
proportion to their length. The manifest records
`estimated_length_weighted` and the reason: `low_match_ratio`,
`low_time_coverage`, or `low_match_ratio_and_time_coverage`.

Words that Whisper drops receive time from the surrounding gap or neighboring
words, with a minimum of 0.18 seconds when the audio has enough time.
Captions are sized using the rendered font, falling back to an estimated width
if that font cannot be loaded.
