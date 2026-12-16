# Standard library imports
import contextlib

from selenium.webdriver.common.by import By

# Third-party imports
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

# Internal imports
import ktp_controller.abitti2.naksu2
import ktp_controller.schemas
from ktp_controller import SETTINGS

# Relative imports
from .utils import random_artificial_hetu


class _Base:
    def __init__(self, browser: WebDriver):
        self.browser = browser
        self.wait = WebDriverWait(browser, 30)

    def find(self, locator):
        return self.wait.until(EC.visibility_of_element_located(locator))

    def find_not(self, locator):
        return self.wait.until_not(EC.visibility_of_element_located(locator))

    def click(self, locator):
        self.wait.until(EC.element_to_be_clickable(locator)).click()

    def enter_text(self, locator, text):
        self.find(locator).send_keys(text)

    @contextlib.contextmanager
    def switch_to_iframe(self, name):
        try:
            self.wait.until(EC.frame_to_be_available_and_switch_to_it((By.NAME, name)))
            yield
        finally:
            self.browser.switch_to.parent_frame()


def _button_by_text(text):
    return (By.XPATH, f'//button[text()="{text}"]')


class Abitti2Student(_Base):
    def __init__(self, browser: WebDriver):
        super().__init__(browser)
        self.hetu = random_artificial_hetu()
        self.first_name = "Tester"
        self.last_name = "Tester"
        self.email = (
            f"tester.tester.{self.hetu}@test.invalid"  # RF2606 reserves .invalid
        )

    def _radio_button_by_name_and_value(self, name, value):
        escaped_value = self.browser.execute_script(
            "return CSS.escape(arguments[0]);", value
        )

        return (
            By.CSS_SELECTOR,
            f'input[type="radio"][name="{name}"][value="{escaped_value}"]',
        )

    def load(self):
        abitti2_domain = ktp_controller.abitti2.naksu2.read_domain()
        self.browser.get(f"https://{abitti2_domain}:8010/")

    def accept_eula(self):
        self.click(_button_by_text("Hyväksyn käyttöehdot ja valvonnan"))

    def register(self):
        self.enter_text((By.ID, "firstNames"), self.first_name)
        self.enter_text((By.ID, "lastName"), self.last_name)
        self.enter_text((By.ID, "ssn"), self.hetu)
        self.enter_text((By.ID, "email"), self.email)
        self.click(_button_by_text("Siirry kokeen valintaan"))

    def select_exam(self, *, exam_uuid):
        self.click(self._radio_button_by_name_and_value("exam-language", "fi-FI"))
        self.click(self._radio_button_by_name_and_value("exam", exam_uuid))
        self.click(_button_by_text("Vahvista koevalinta"))

    def enter_access_code(
        self, *, access_code: ktp_controller.schemas.StudentAccessCode
    ):
        self.find_not((By.CSS_SELECTOR, 'div[data-testid="wait-for-approval"]'))

        for i, c in enumerate(access_code.key_code):
            self.click((By.ID, f"keycode-input-{i}"))
            self.enter_text((By.ID, f"keycode-input-{i}"), c)
        for i, c in enumerate(access_code.verification_code):
            self.click((By.ID, f"autorization-code-input-{i}"))
            self.enter_text((By.ID, f"autorization-code-input-{i}"), c)  # Typo by YTL

        self.find((By.CSS_SELECTOR, 'div[data-testid="wait-for-approval"]'))

    def start_exam(
        self,
        *,
        exam_uuid,
        exam_title,
        access_code: ktp_controller.schemas.StudentAccessCode,
        expect_exam_instructions=True,
    ):
        self.accept_eula()
        self.register()
        self.select_exam(exam_uuid=exam_uuid)
        self.enter_access_code(access_code=access_code)
        if expect_exam_instructions:
            self.click(
                (By.CSS_SELECTOR, 'button[data-testid="close-exam-instructions"]')
            )
        with self.switch_to_iframe("exam"):
            self.find(
                (
                    By.XPATH,
                    f"//h1[@id='title' and contains(text(), '{exam_title}')]",
                )
            )

    def relogin(self):
        self.click(_button_by_text("Kirjaudu uudelleen"))

    def end_exam(self):
        with self.switch_to_iframe("exam"):
            self.click(_button_by_text("Siirry tarkastelemaan vastauksiasi"))
            self.click(self.find((By.CSS_SELECTOR, 'button[id="endSession"]')))

    def disconnect(self):
        # Simulates the student closing the browser tab mid-exam,
        # without going through Abitti2's own end-of-exam flow. The
        # replacement blank tab is opened *before* the exam tab is
        # closed: closing a WebDriver's last remaining window ends
        # its whole session (InvalidSessionIdException), so the
        # browser must never be left with zero open windows.
        exam_window = self.browser.current_window_handle
        self.browser.switch_to.new_window("tab")
        self.browser.switch_to.window(exam_window)
        self.browser.close()
        self.browser.switch_to.window(self.browser.window_handles[0])


class WuiInvigilator(_Base):
    def _url(self, path):
        domain = ktp_controller.abitti2.naksu2.read_domain()
        return f"https://{domain}:{SETTINGS.wui_tls_port}{path}"

    def load(self):
        self.browser.get(self._url("/login"))

    def login(self, *, username, password):
        self.enter_text((By.ID, "username"), username)
        self.enter_text((By.ID, "password"), password)
        self.click((By.CSS_SELECTOR, 'form[action$="/login"] button[type="submit"]'))

    def go_to_landing_page(self):
        self.browser.get(self._url("/"))

    def go_to_invigilator_page(self):
        self.browser.get(self._url("/invigilator/"))

    def end_student_exam(self, *, student_uuid):
        self.click(
            (
                By.CSS_SELECTOR,
                f'button.end-exam-button[data-student-uuid="{student_uuid}"]',
            )
        )
        self.click((By.CSS_SELECTOR, ".end-exam-confirm-yes"))
