#!/usr/bin/env python3
# ABOUTME: Analyzes Firefox profiler captures (.json / .json.gz).
# ABOUTME: Provides summary, marker, thread, network, paint, GC, and page load analysis.

import json
import gzip
import argparse
import sys
from collections import defaultdict
from pathlib import Path


def load_profile(path):
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as f:
        return json.load(f)


def get_shared_strings(data):
    return data.get('shared', {}).get('stringArray', [])


def get_profile_time_range(data):
    """Return (min_time, max_time) across all threads from marker/sample times."""
    min_t, max_t = float('inf'), float('-inf')
    for t in data.get('threads', []):
        markers = t.get('markers', {})
        for st in markers.get('startTime', []):
            if st and st > 0:
                min_t = min(min_t, st)
                max_t = max(max_t, st)
        for et in markers.get('endTime', []):
            if et and et > 0:
                max_t = max(max_t, et)
    if min_t == float('inf'):
        return 0, 0
    return min_t, max_t


def iter_markers(data, name_filter=None, thread_filter=None):
    """Yield (thread_name, marker_name, start, end, duration, phase, marker_data) tuples.

    Only computes duration for phase=1 (Interval) markers. Phase 3 (IntervalEnd)
    markers can reference starts from before buffer wrap, producing bogus durations.
    """
    sa = get_shared_strings(data)
    for thread in data.get('threads', []):
        tname = thread.get('name', 'unknown')
        if thread_filter and thread_filter not in tname:
            continue
        markers = thread.get('markers', {})
        if not markers:
            continue
        names = markers.get('name', [])
        starts = markers.get('startTime', [])
        ends = markers.get('endTime', [])
        phases = markers.get('phase', [])
        mdata = markers.get('data', [])
        for i, idx in enumerate(names):
            mname = sa[idx] if idx < len(sa) else '?'
            if name_filter and name_filter not in mname:
                continue
            st = starts[i] if i < len(starts) else None
            et = ends[i] if i < len(ends) else None
            phase = phases[i] if i < len(phases) else None
            md = mdata[i] if i < len(mdata) else {}
            # Only compute duration for Interval (phase=1) markers
            dur = None
            if phase == 1 and st and et and et > 0 and st > 0:
                dur = et - st
            yield tname, mname, st, et, dur, phase, md


def fmt_dur(ms):
    if ms is None:
        return 'N/A'
    if ms < 0.001:
        return f'{ms*1000000:.0f}ns'
    if ms < 1:
        return f'{ms*1000:.0f}us'
    if ms < 1000:
        return f'{ms:.1f}ms'
    return f'{ms/1000:.2f}s'


def fmt_bytes(b):
    if b < 1024:
        return f'{b}B'
    if b < 1024 * 1024:
        return f'{b/1024:.1f}KB'
    return f'{b/(1024*1024):.1f}MB'


def percentile(sorted_vals, p):
    if not sorted_vals:
        return 0
    idx = int(len(sorted_vals) * p / 100)
    return sorted_vals[min(idx, len(sorted_vals) - 1)]


def print_stats(durations, indent=2):
    if not durations:
        print(f'{" "*indent}No duration data')
        return
    durations = sorted(durations)
    pad = ' ' * indent
    print(f'{pad}Count:  {len(durations)}')
    print(f'{pad}Min:    {fmt_dur(min(durations))}')
    print(f'{pad}Median: {fmt_dur(percentile(durations, 50))}')
    print(f'{pad}P95:    {fmt_dur(percentile(durations, 95))}')
    print(f'{pad}P99:    {fmt_dur(percentile(durations, 99))}')
    print(f'{pad}Max:    {fmt_dur(max(durations))}')
    print(f'{pad}Avg:    {fmt_dur(sum(durations)/len(durations))}')


def print_histogram(durations, indent=2, max_bars=15):
    if not durations:
        return
    durations = sorted(durations)
    lo, hi = durations[0], durations[-1]
    if hi <= lo:
        return
    span = hi - lo
    for bucket_size in [0.1, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 5000]:
        if span / bucket_size <= max_bars:
            break
    else:
        bucket_size = span / max_bars

    buckets = defaultdict(int)
    for d in durations:
        b = int((d - lo) / bucket_size) * bucket_size + lo
        buckets[b] += 1

    pad = ' ' * indent
    max_count = max(buckets.values())
    bar_scale = 40 / max_count if max_count > 0 else 1

    for b in sorted(buckets.keys())[:max_bars]:
        count = buckets[b]
        bar = '#' * max(1, int(count * bar_scale))
        print(f'{pad}{fmt_dur(b):>8}-{fmt_dur(b + bucket_size):<8} {count:4} {bar}')


# ── Subcommands ──────────────────────────────────────────────────────────────

def cmd_summary(args):
    data = load_profile(args.profile)
    meta = data.get('meta', {})

    print(f'Profile: {Path(args.profile).name}')
    print(f'Product: {meta.get("product", "?")} {meta.get("misc", "")}')
    print(f'Platform: {meta.get("platform", "?")} / {meta.get("oscpu", "?")}')

    config = meta.get('configuration', {})
    if config.get('features'):
        print(f'Features: {", ".join(config["features"])}')
    print(f'Interval: {meta.get("interval", "?")}ms')

    min_t, max_t = get_profile_time_range(data)
    if max_t > min_t:
        print(f'Duration: {fmt_dur(max_t - min_t)}')

    # Pages
    pages = data.get('pages', [])
    content_pages = [p for p in pages
                     if not p.get('url', '').startswith('chrome://')
                     and not p.get('url', '').startswith('about:')
                     and not p.get('url', '').startswith('moz-extension://')]
    if content_pages:
        seen = set()
        unique = []
        for p in content_pages:
            url = p.get('url', '?')
            if url not in seen:
                seen.add(url)
                unique.append(url)
        print(f'\nContent pages ({len(unique)}):')
        for url in unique:
            print(f'  {url[:120]}')

    # Threads overview
    threads = data.get('threads', [])
    print(f'\nThreads: {len(threads)}')

    thread_info = []
    for t in threads:
        name = t.get('name', '?')
        pid = t.get('pid', '?')
        markers = t.get('markers', {})
        n_markers = len(markers.get('name', [])) if markers else 0
        samples = t.get('samples', {})
        n_samples = len(samples.get('time', samples.get('timeDeltas', [])))
        if n_markers > 0 or n_samples > 0:
            thread_info.append((name, pid, n_markers, n_samples))

    thread_info.sort(key=lambda x: -(x[2] + x[3]))
    for name, pid, nm, ns in thread_info[:20]:
        parts = [f'{nm} markers' if nm else '', f'{ns} samples' if ns else '']
        detail = ', '.join(p for p in parts if p)
        print(f'  {name} (pid {pid}): {detail}')
    if len(thread_info) > 20:
        print(f'  ... and {len(thread_info) - 20} more')

    # Marker type summary
    sa = get_shared_strings(data)
    type_counts = defaultdict(int)
    for t in threads:
        markers = t.get('markers', {})
        for idx in markers.get('name', []):
            if idx < len(sa):
                type_counts[sa[idx]] += 1

    print(f'\nMarker types: {len(type_counts)}')
    print('Top 15 by count:')
    for name, count in sorted(type_counts.items(), key=lambda x: -x[1])[:15]:
        print(f'  {count:6}  {name}')

    # Counters
    counters = data.get('counters', [])
    if counters:
        counter_names = set()
        for c in counters:
            counter_names.add(f'{c.get("name", "?")} ({c.get("category", "?")})')
        print(f'\nCounters: {len(counters)} ({", ".join(sorted(counter_names))})')


def cmd_markers(args):
    data = load_profile(args.profile)

    markers = list(iter_markers(data, name_filter=args.name, thread_filter=args.thread))
    print(f'Markers matched: {len(markers)}')

    if not markers:
        return

    by_name = defaultdict(list)
    for tname, mname, st, et, dur, phase, md in markers:
        by_name[mname].append((tname, st, et, dur, md))

    for mname in sorted(by_name.keys(), key=lambda k: -len(by_name[k])):
        entries = by_name[mname]
        durations = [dur for _, _, _, dur, _ in entries if dur is not None and dur > 0]
        print(f'\n{mname} ({len(entries)} total, {len(durations)} with duration)')
        if durations:
            print_stats(durations)
            if args.histogram:
                print('  Distribution:')
                print_histogram(durations, indent=4)

        if args.slowest and durations:
            with_dur = [(dur, tname, st, md) for tname, st, _, dur, md in entries
                        if dur is not None and dur > 0]
            with_dur.sort(key=lambda x: -x[0])
            print(f'  Slowest {min(args.slowest, len(with_dur))}:')
            for dur, tname, st, md in with_dur[:args.slowest]:
                extra = ''
                if isinstance(md, dict):
                    for key in ['name', 'host', 'url', 'URI', 'eventType']:
                        if key in md:
                            extra = f' ({md[key][:80]})'
                            break
                print(f'    {fmt_dur(dur):>10}  [{tname}] @{st:.0f}{extra}')


def cmd_network(args):
    data = load_profile(args.profile)

    # Collect Network-typed markers grouped by channel ID
    by_id = defaultdict(dict)
    for tname, mname, st, et, dur, phase, md in iter_markers(data, thread_filter=args.thread):
        if not isinstance(md, dict) or md.get('type') != 'Network':
            continue
        chan_id = md.get('id')
        status = md.get('status', '')
        if chan_id is not None:
            by_id[chan_id][status] = md

    requests = []
    for chan_id, statuses in by_id.items():
        stop = statuses.get('STATUS_STOP')
        start = statuses.get('STATUS_START')
        if not stop:
            continue

        uri = stop.get('URI', start.get('URI', '?') if start else '?')
        req_status = stop.get('requestStatus', '')

        start_time = stop.get('startTime')
        end_time = stop.get('endTime')
        total = (end_time - start_time) if (start_time and end_time) else None

        request_start = stop.get('requestStart')
        response_start = stop.get('responseStart')
        response_end = stop.get('responseEnd')

        dns_start = stop.get('domainLookupStart')
        dns_end = stop.get('domainLookupEnd')
        connect_start = stop.get('connectStart')
        connect_end = stop.get('connectEnd')

        ttfb = (response_start - start_time) if (response_start and start_time) else None
        dns_dur = (dns_end - dns_start) if (dns_start and dns_end) else None
        connect_dur = (connect_end - connect_start) if (connect_start and connect_end) else None
        download_dur = (response_end - response_start) if (response_start and response_end) else None

        requests.append({
            'uri': uri, 'total': total, 'ttfb': ttfb,
            'dns': dns_dur, 'connect': connect_dur, 'download': download_dur,
            'start_time': start_time,
            'method': stop.get('requestMethod', '?'),
            'http_version': stop.get('httpVersion', '?'),
            'response_status': stop.get('responseStatus'),
            'content_type': stop.get('contentType', ''),
            'bytes': stop.get('count'),
            'cache': stop.get('cache', ''),
            'request_status': req_status,
        })

    # Filter out aborted/cancelled if requested
    if not args.all:
        requests = [r for r in requests if r['request_status'] == 'NS_OK']

    if not requests:
        print('No completed network requests found.' +
              (' Try --all to include aborted requests.' if not args.all else ''))
        return

    print(f'Network requests: {len(requests)}')

    # Overall timing stats
    totals = [r['total'] for r in requests if r['total'] is not None and r['total'] > 0]
    ttfbs = [r['ttfb'] for r in requests if r['ttfb'] is not None and r['ttfb'] > 0]
    dns_times = [r['dns'] for r in requests if r['dns'] is not None and r['dns'] > 0]
    connect_times = [r['connect'] for r in requests if r['connect'] is not None and r['connect'] > 0]
    download_times = [r['download'] for r in requests if r['download'] is not None and r['download'] > 0]

    if totals:
        print('\nTotal duration (start -> stop):')
        print_stats(totals)
        if args.histogram:
            print_histogram(totals)

    if ttfbs:
        print('\nTime to first byte (start -> responseStart):')
        print_stats(ttfbs)

    if dns_times:
        print(f'\nDNS lookup ({len(dns_times)} requests with DNS):')
        print_stats(dns_times)

    if connect_times:
        print(f'\nTCP connect ({len(connect_times)} requests with connect):')
        print_stats(connect_times)

    if download_times:
        print(f'\nDownload time ({len(download_times)} requests):')
        print_stats(download_times)

    # HTTP version breakdown
    by_version = defaultdict(int)
    for r in requests:
        by_version[r['http_version']] += 1
    if by_version:
        print(f'\nHTTP versions: {", ".join(f"{v}: {c}" for v, c in sorted(by_version.items()))}')

    # Cache breakdown
    by_cache = defaultdict(int)
    for r in requests:
        by_cache[r['cache']] += 1
    if by_cache:
        print(f'Cache: {", ".join(f"{v}: {c}" for v, c in sorted(by_cache.items()))}')

    # Slowest requests
    requests.sort(key=lambda x: -(x['total'] or 0))
    n = min(args.limit, len(requests))
    print(f'\nSlowest {n} requests:')
    for r in requests[:n]:
        ttfb_str = fmt_dur(r['ttfb']) if r['ttfb'] else '?'
        size_str = fmt_bytes(r['bytes']) if r['bytes'] else '?'
        uri_display = r['uri'][:90] if r['uri'] else '?'
        status = r['response_status'] or '?'
        print(f'  {fmt_dur(r["total"]):>10} (TTFB {ttfb_str:>8}) {r["method"]:>4} {status:>3} {size_str:>8}  {uri_display}')


def cmd_paint(args):
    data = load_profile(args.profile)

    paint_markers = [
        'RefreshDriverTick', 'Styles', 'Reflow (interruptible)', 'Reflow (sync)',
        'DisplayList', 'WrDisplayList', 'Composite #1', 'CompositeToTarget',
        'SetDisplayList', 'ForwardDPTransaction', 'EmptyTransaction',
    ]

    found = {}
    for tname, mname, st, et, dur, phase, md in iter_markers(data, thread_filter=args.thread):
        if mname in paint_markers:
            found.setdefault(mname, []).append(dur)

    if not found:
        print('No paint/rendering markers found.')
        return

    for mname in paint_markers:
        if mname not in found:
            continue
        durations = [d for d in found[mname] if d is not None and d > 0]
        total = len(found[mname])
        print(f'{mname} ({total} total, {len(durations)} with duration)')
        if durations:
            print_stats(durations)
            if args.histogram:
                print_histogram(durations)
        print()

    # Frame rate estimate from RefreshDriverTick
    rdt = found.get('RefreshDriverTick', [])
    rdt_durs = [d for d in rdt if d is not None and d > 0]
    if rdt_durs:
        avg_tick = sum(rdt_durs) / len(rdt_durs)
        est_fps = 1000 / avg_tick if avg_tick > 0 else 0
        print(f'Estimated avg frame time: {fmt_dur(avg_tick)} (~{est_fps:.0f} fps)')

        long_frames = [d for d in rdt_durs if d > 16.67]
        if long_frames:
            pct = len(long_frames) / len(rdt_durs) * 100
            print(f'Frames > 16.67ms (below 60fps): {len(long_frames)} ({pct:.1f}%)')
        very_long = [d for d in rdt_durs if d > 50]
        if very_long:
            pct = len(very_long) / len(rdt_durs) * 100
            print(f'Frames > 50ms (jank): {len(very_long)} ({pct:.1f}%)')


def cmd_gc(args):
    data = load_profile(args.profile)

    gc_types = ['GCMajor', 'GCMinor', 'GCSlice', 'GC Interrupt', 'CC', 'CCSlice',
                'ForgetSkippable', 'IdlePurge']

    found = {}
    for tname, mname, st, et, dur, phase, md in iter_markers(data, thread_filter=args.thread):
        if mname in gc_types:
            found.setdefault(mname, []).append(dur)

    if not found:
        print('No GC/CC markers found.')
        return

    for mname in gc_types:
        if mname not in found:
            continue
        entries = found[mname]
        durations = [d for d in entries if d is not None and d > 0]
        print(f'{mname} ({len(entries)} total, {len(durations)} with duration)')
        if durations:
            print_stats(durations)
            print(f'  Total: {fmt_dur(sum(durations))}')
            if args.histogram:
                print_histogram(durations)
        print()

    all_pause = []
    for mname in ['GCMajor', 'GCSlice', 'CC', 'CCSlice']:
        if mname in found:
            all_pause.extend(d for d in found[mname] if d is not None and d > 0)
    if all_pause:
        print(f'Total GC+CC pause time: {fmt_dur(sum(all_pause))}')
        print(f'Total GC+CC events: {len(all_pause)}')


def cmd_pageload(args):
    data = load_profile(args.profile)

    metrics = ['DOMContentLoaded', 'DocumentLoad', 'FirstContentfulPaint',
               'FirstContentfulComposite', 'FirstNonBlankPaint',
               'LargestContentfulPaint', 'TimeToFirstInteractive (TTFI)']

    found = defaultdict(list)
    for tname, mname, st, et, dur, phase, md in iter_markers(data):
        if mname in metrics:
            found[mname].append({
                'thread': tname, 'start': st, 'end': et, 'duration': dur,
                'data': md
            })

    if not found:
        print('No page load markers found.')
        return

    for mname in metrics:
        if mname not in found:
            continue
        entries = found[mname]
        print(f'{mname}: {len(entries)} events')
        for e in entries:
            extra = ''
            if isinstance(e['data'], dict):
                for key in ['name', 'url', 'URI']:
                    if key in e['data']:
                        extra = f'  {e["data"][key][:100]}'
                        break
            if e['duration'] is not None:
                print(f'  {fmt_dur(e["duration"]):>10}  [{e["thread"]}]{extra}')
            elif e['start']:
                print(f'  @{e["start"]:.0f}ms  [{e["thread"]}]{extra}')
        print()


def cmd_search(args):
    data = load_profile(args.profile)
    sa = get_shared_strings(data)

    type_counts = defaultdict(int)
    type_has_duration = defaultdict(int)
    for t in data.get('threads', []):
        markers = t.get('markers', {})
        names = markers.get('name', [])
        phases = markers.get('phase', [])
        starts = markers.get('startTime', [])
        ends = markers.get('endTime', [])
        for i, idx in enumerate(names):
            if idx < len(sa):
                mname = sa[idx]
                if args.query.lower() in mname.lower():
                    type_counts[mname] += 1
                    phase = phases[i] if i < len(phases) else None
                    st = starts[i] if i < len(starts) else None
                    et = ends[i] if i < len(ends) else None
                    if phase == 1 and st and et and et > 0 and st > 0:
                        type_has_duration[mname] += 1

    if not type_counts:
        print(f'No markers matching "{args.query}"')
        return

    print(f'Markers matching "{args.query}":')
    for name, count in sorted(type_counts.items(), key=lambda x: -x[1]):
        dur_count = type_has_duration.get(name, 0)
        dur_info = f', {dur_count} with duration' if dur_count else ''
        print(f'  {count:6}  {name}{dur_info}')


def main():
    parser = argparse.ArgumentParser(
        description='Analyze Firefox profiler captures',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Examples:\n'
               '  analyze.py summary profile.json.gz\n'
               '  analyze.py markers profile.json.gz --name nsHttpChannel --slowest 10\n'
               '  analyze.py network profile.json.gz --histogram\n'
               '  analyze.py paint profile.json.gz\n'
               '  analyze.py gc profile.json.gz\n'
               '  analyze.py pageload profile.json.gz\n'
               '  analyze.py search profile.json.gz "DNS"\n'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    p = sub.add_parser('summary', help='Profile overview: meta, threads, marker types, pages')
    p.add_argument('profile')

    p = sub.add_parser('markers', help='Analyze markers by type with timing stats')
    p.add_argument('profile')
    p.add_argument('--name', '-n', help='Filter marker names (substring match)')
    p.add_argument('--thread', '-t', help='Filter by thread name (substring match)')
    p.add_argument('--slowest', '-s', type=int, default=0, help='Show N slowest per type')
    p.add_argument('--histogram', '-H', action='store_true')

    p = sub.add_parser('network', help='HTTP request analysis from Network markers')
    p.add_argument('profile')
    p.add_argument('--thread', '-t', help='Filter by thread name')
    p.add_argument('--limit', '-l', type=int, default=15, help='Number of slowest requests')
    p.add_argument('--all', '-a', action='store_true', help='Include aborted/cancelled requests')
    p.add_argument('--histogram', '-H', action='store_true')

    p = sub.add_parser('paint', help='Rendering pipeline analysis')
    p.add_argument('profile')
    p.add_argument('--thread', '-t', help='Filter by thread name')
    p.add_argument('--histogram', '-H', action='store_true')

    p = sub.add_parser('gc', help='GC/CC pause analysis')
    p.add_argument('profile')
    p.add_argument('--thread', '-t', help='Filter by thread name')
    p.add_argument('--histogram', '-H', action='store_true')

    p = sub.add_parser('pageload', help='Page load metrics (FCP, LCP, TTFI, etc.)')
    p.add_argument('profile')

    p = sub.add_parser('search', help='Search for marker types by name')
    p.add_argument('profile')
    p.add_argument('query', help='Substring to search for')

    args = parser.parse_args()

    commands = {
        'summary': cmd_summary,
        'markers': cmd_markers,
        'network': cmd_network,
        'paint': cmd_paint,
        'gc': cmd_gc,
        'pageload': cmd_pageload,
        'search': cmd_search,
    }
    commands[args.command](args)


if __name__ == '__main__':
    main()
