"""Entry point for the frozen desktop service."""

if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == '--resolve':
        import json
        import socket
        print(json.dumps(sorted({(row[0], row[4][0]) for row in
                                 socket.getaddrinfo(sys.argv[2], 443, type=socket.SOCK_STREAM)})))
    elif len(sys.argv) == 3 and sys.argv[1] == '--apply-update':
        from backend.update_worker import run
        run(sys.argv[2])
    elif len(sys.argv) == 5 and sys.argv[1] == '--engine-worker':
        from backend.engine_worker import run
        run(*sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == '--repair-helper':
        from backend.repair_helper import run
        run(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == '--tun-helper':
        from backend.tun_helper import run
        run(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == '--worker':
        from backend.worker import run
        run(sys.argv[2])
    else:
        from backend.service import main
        main(watch_parent=True)
