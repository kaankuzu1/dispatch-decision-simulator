from __future__ import annotations

import argparse

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(prog="dispatchsim", description="Serve the app and its API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8470)
    args = parser.parse_args()
    uvicorn.run("dispatchsim.api:create_app", factory=True, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
