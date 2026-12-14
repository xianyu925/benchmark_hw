"""Interface skeleton: connect the course Agent here. This file is not a model."""
import argparse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--trace", required=True)
    parser.add_argument("--base-url", default="")
    args = parser.parse_args()
    # TODO: read args.prompt and invoke the actual course Agent framework.
    # Restrict its tools to args.workspace and the allowed service URL.
    # Stream actual observable messages and tool events into args.trace (JSONL).
    # Keep API keys in environment variables, outside tracked configuration files.
    print("Adapter is not connected. Fill in the course Agent integration before baseline testing.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
