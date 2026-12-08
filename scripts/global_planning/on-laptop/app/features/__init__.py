from app.registry import autoload

autoload(__name__, __path__)   # imports every module in this folder -> they self-register
