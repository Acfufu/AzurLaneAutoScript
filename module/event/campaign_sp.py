import os
from contextlib import suppress

from module.config.config import TaskEnd
from module.event.base import EventBase
from module.logger import logger


class CampaignSP(EventBase):
    def run(self, *args, **kwargs):
        event = self.get_capsule_event(self.config.Campaign_Event) or self
        folder = event.event_folder
        # Map data lives in .yaml since Phase 4A (legacy .py fallback kept)
        if not (os.path.isfile(f'./campaign/{folder}/sp.py')
                or os.path.isfile(f'./campaign/{folder}/sp.yaml')):
            logger.info(f'No SP stage in {folder}, skip')
            self.config.Scheduler_Enable = False
            self.config.task_stop()

        with suppress(TaskEnd):  # Catch task switch
            event.run_stage(self.config.Campaign_Name, folder=folder, total=1)
        if event.run_count > 0:
            self.config.task_delay(server_update=True)
        else:
            self.config.task_stop()
