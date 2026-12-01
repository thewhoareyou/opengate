#!/usr/bin/env python3
"""Dev launcher: python3 run.py  (production: uvicorn opengate.main:app)"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("opengate.main:app", host="127.0.0.1", port=8000, reload=True)
