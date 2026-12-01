"""Run the host API behind an HTTPS proxy, bound only to loopback."""
import argparse
import logging
import os
from pathlib import Path
import signal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--check", action="store_true", help="Verify configuration and DB grants, then exit")
    args = parser.parse_args()
    from dotenv import dotenv_values
    values = dotenv_values(args.env_file, interpolate=False)
    # Deliberately separate from the workers' .env; no daemon is imported.
    if not values:
        raise SystemExit("Gateway environment file is missing or empty")
    os.environ.update({name: value for name, value in values.items() if value is not None})
    for name in ("PGSERVICE", "PGSERVICEFILE", "PGHOSTADDR", "PGOPTIONS"):
        os.environ.pop(name, None)
    from outreach_gateway.app import App, Config
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    app = None
    try:
        app = App(Config.from_env())
        app.readiness()
        if args.check:
            print("Gateway configuration and restricted local database roles verified.")
            return
        from waitress import create_server
        server = create_server(app, host="127.0.0.1", port=args.port, threads=8,
                               max_request_body_size=512 * 1024, max_request_header_size=16384,
                               channel_timeout=20, connection_limit=128, backlog=128,
                               expose_tracebacks=False, clear_untrusted_proxy_headers=True)
        def stop(*_):
            server.close()
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, stop)
        print(f"Gateway listening on loopback port {args.port}; HTTPS proxy required.", flush=True)
        try:
            server.run()
        except KeyboardInterrupt:
            server.close()
    except Exception as exc:
        raise SystemExit(f"Gateway could not start ({type(exc).__name__}); check configuration and role grants.") from None
    finally:
        if app is not None:
            app.close()


if __name__ == "__main__":
    main()
