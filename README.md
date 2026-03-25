# Firefox Profiler Analyzer

CLI tool for analyzing Firefox profiler captures (`.json` / `.json.gz`) offline. Extracts timing stats, network requests, rendering performance, GC pauses, and page load metrics from profile data exported from [profiler.firefox.com](https://profiler.firefox.com).

## AI Tooling Instructions

This tool is designed to be invoked by AI agents (e.g. Claude Code, ChatGPT Code Interpreter) to analyze Firefox profiler captures as part of performance investigations.

### Setup

- **Python 3.6+** required. No third-party dependencies.
- Single file: `analyze.py`

### How to use

The tool takes a Firefox profiler JSON export (optionally gzip-compressed) and a subcommand:

```bash
python analyze.py <subcommand> <profile.json.gz> [options]
```

### Subcommands

| Subcommand | Purpose | Key options |
|------------|---------|-------------|
| `summary`  | Profile overview: metadata, threads, marker types, pages | |
| `markers`  | Timing stats for markers by type | `--name` filter, `--thread` filter, `--slowest N`, `--histogram` |
| `network`  | HTTP request analysis (timing breakdown, TTFB, DNS, cache) | `--limit N`, `--all` (include aborted), `--histogram` |
| `paint`    | Rendering pipeline analysis (frame times, jank detection) | `--thread` filter, `--histogram` |
| `gc`       | GC/CC pause analysis | `--thread` filter, `--histogram` |
| `pageload` | Page load metrics (FCP, LCP, TTFI, DOMContentLoaded, etc.) | |
| `search`   | Find marker types by name substring | |

### Recommended workflow for AI agents

1. **Start with `summary`** to understand what the profile contains (threads, marker types, pages, duration).
2. **Use `search`** to check if specific marker types exist before querying them.
3. **Drill into specifics** with `markers`, `network`, `paint`, `gc`, or `pageload` depending on the investigation.
4. Use `--slowest N` on `markers` to identify the worst offenders.
5. Use `--histogram` on any timing subcommand for distribution shape.

### Example session

```bash
# Overview of what's in the profile
python analyze.py summary capture.json.gz

# Search for markers related to content
python analyze.py search capture.json.gz "Contentful"

# Analyze page load timing
python analyze.py pageload capture.json.gz

# Network request breakdown
python analyze.py network capture.json.gz --limit 20 --histogram

# Find slowest style recalcs
python analyze.py markers capture.json.gz --name Styles --slowest 5

# GC pause impact
python analyze.py gc capture.json.gz --histogram
```

### Output format

All output is plain text to stdout. Timing values are human-readable (ns/us/ms/s auto-scaled). Stats include count, min, median, P95, P99, max, and average. Histograms use ASCII bars.

### Obtaining profile data

Export from [profiler.firefox.com](https://profiler.firefox.com) or capture programmatically via `about:profiling`. The tool accepts both `.json` and `.json.gz` files.
