import sys
import traceback

try:
    from y2s.cli import main
    main()
except KeyboardInterrupt:
    pass
except Exception:
    traceback.print_exc()
    sys.exit(1)
