"""Domain capabilities share Harness and policy, not domain-specific logic."""


def stages_for(domain):
    if domain == "testcases":
        from .testcases import stages
    elif domain == "ui":
        from .ui import stages
    else:
        from .patent import stages
    return stages()
