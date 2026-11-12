"""Model engines. One engine per job kind ("family"): "concepts", "cast", "views" and "cast_mv"."""


def make_engine(family: str, fake: bool = False, **opts):
    if fake:
        from .fake import FakeCastEngine, FakeConceptEngine, FakeViewsEngine
        return {"concepts": FakeConceptEngine, "cast": FakeCastEngine, "cast_mv": FakeCastEngine, "views": FakeViewsEngine}[family](**opts)
    if family == "concepts":
        from .concept import ConceptEngine
        return ConceptEngine(**opts)
    if family == "cast":
        from .hunyuan import HunyuanEngine
        return HunyuanEngine(**opts)
    if family == "cast_mv":
        from .hunyuan import MV_SHAPE_MODEL, HunyuanEngine
        return HunyuanEngine(shape_model=MV_SHAPE_MODEL, family="cast_mv", **opts)
    if family == "views":
        from .qwen import QwenEngine
        return QwenEngine(**opts)
    raise ValueError(f"unknown engine family: {family}")
