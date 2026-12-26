"""Issue a short-lived API credential from a trusted operator environment."""
import argparse

from backend.app.security import Principal, issue_token


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--role", choices=["viewer", "reviewer"], required=True)
    parser.add_argument("--ttl", type=int, default=3600)
    args = parser.parse_args()
    import os
    if not os.environ.get("RECONGUARD_AUTH_SECRET"):
        parser.error("RECONGUARD_AUTH_SECRET must be configured")
    print(issue_token(Principal(args.workspace, args.subject, args.role), args.ttl))


if __name__ == "__main__":
    main()
