"""Domain capabilities share Harness and policy, not domain-specific logic."""


def stages_for(domain, task=None):
    if domain == "optimistic_lock":
        from .optimistic_lock import stages
        return stages()
    if domain == "testcases":
        from .testcases import stages
    elif domain == "errorcodes":
        from .errorcodes import stages
    elif domain == "ui":
        from .ui import stages
    else:
        from .patent import stages
    return stages(task) if domain in {"ui", "patent"} else stages()
