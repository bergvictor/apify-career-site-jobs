import asyncio

from .main import main

# Entry point used by `python -m src` (locally and in the Docker image).
asyncio.run(main())
