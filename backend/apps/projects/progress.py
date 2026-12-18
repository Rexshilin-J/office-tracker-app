"""
ONE rule for "how far along is this project", used by the staff app and the
client portal so the two can never disagree:

  * project has stages  -> average of the stages' progress_percent
                           (a Completed stage is always 100, a Pending one 0)
  * project has no stage -> completed tasks / total tasks
"""


def percent(stage_count, stage_progress_sum, done_tasks, total_tasks):
    if stage_count:
        return round(stage_progress_sum / stage_count)
    if total_tasks:
        return round(done_tasks * 100 / total_tasks)
    return 0
