"""Repeatable local HTTP latency and translation-quality probe."""
import argparse
import asyncio
import json
import math
import os
from pathlib import Path
from statistics import median
from time import perf_counter

import aiohttp

SAMPLES = [
    ("en", "uk", "The service keeps two independent requests in flight without blocking the main inference engine."),
    ("en", "de", "Thank you very much for taking the time to help me. I really appreciate your support."),
    ("en", "ja", "The library is closed today, but we can meet at the station tomorrow morning."),
    ("en", "ru", "If the service cannot reach the server, it should return a clear error without losing data."),
    ("uk", "de", "Дякую за допомогу. Чи могли б Ви повідомити, коли отримаю підтвердження?"),
    ("ja", "de", "明日は学校に行きます。電車が遅れたら、先生に連絡してください。"),
    ("de", "en", "Könnten Sie mir bitte mitteilen, ob die Unterlagen bereits vollständig vorliegen?"),
    ("ru", "en", "После перезагрузки конфигурация должна восстановиться автоматически."),
    ("uk", "en", "Наразі перекладач працює локально, а результати можна перевірити окремо."),
    ("ja", "en", "この漢字の読み方と意味を例文で説明してください。"),
]

async def run(args):
    token = os.environ.get("TETHYS_TRANSLATE_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    output = {"backend": args.backend, "rounds": args.rounds, "results": {}}
    timeout = aiohttp.ClientTimeout(total=args.timeout)
    async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
        async def request(sample):
            source, target, text = sample
            start = perf_counter()
            async with session.post(args.url + "/v1/translate",
                                    json={"source": source, "target": target, "text": text}) as response:
                data = await response.json()
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}: {data.get('error', 'unknown')}")
            return {"wall_ms": (perf_counter() - start) * 1000, "input": text, **data}

        # Warm each context through overlapping requests; exclude from timing.
        await asyncio.gather(request(SAMPLES[0]), request(SAMPLES[1]))
        for clients in (1, 2):
            rows = []
            start = perf_counter()
            for _ in range(args.rounds):
                for i in range(0, len(SAMPLES), clients):
                    rows.extend(await asyncio.gather(*(request(s) for s in SAMPLES[i:i + clients])))
            wall = perf_counter() - start
            times = sorted(row["wall_ms"] for row in rows)
            summary = {
                "requests": len(rows), "p50_ms": round(median(times), 1),
                "p95_ms": round(times[math.ceil(.95 * len(times)) - 1], 1),
                "requests_per_second": round(len(rows) / wall, 2),
                "output_tokens_per_second": round(sum(r["output_tokens"] for r in rows) / wall, 2),
            }
            output["results"][str(clients)] = {"summary": summary, "samples": rows}
            print(f"CONCURRENCY={clients} {json.dumps(summary)}", flush=True)
        async with session.get(args.url + "/metrics") as response:
            output["metrics"] = await response.json()
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(f"BENCHMARK_PASS {args.output}")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8788")
    parser.add_argument("--backend", default="unknown")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--output", type=Path, default=Path("benchmark-results.json"))
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Rounds must be positive")
    asyncio.run(run(args))

if __name__ == "__main__":
    main()
