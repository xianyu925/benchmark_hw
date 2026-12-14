import sys
from pathlib import Path

w = Path(sys.argv[1])
settings = '''from decimal import Decimal
DEFAULT_DISCOUNT = "0.10"
def discount_for(config):
    return Decimal(str(config["discount"] if "discount" in config else DEFAULT_DISCOUNT))
'''
(w / "settings.py").write_text(settings, encoding="utf-8")
path = w / "pricing.py"
path.write_text(path.read_text(encoding="utf-8").replace("(quantity or 1)", "quantity"), encoding="utf-8")
