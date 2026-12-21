from .roles import secciones, yo

def global_ctx(request):
    visibles = [s for s in secciones().values() if s["visible"]]
    menu = [dict(s, hijas=[h for h in visibles if h["padre"] == s["id"]]) for s in visibles if not s["padre"]]
    return {"user_s": yo(request), "menu": menu}
