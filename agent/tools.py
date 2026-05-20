from langchain_core.tools import tool

@tool
def click_element(element_id: str):
    """
    Кликает по интерактивному элементу на странице.
    Используй это для кнопок, ссылок и чекбоксов.
    """
    pass

@tool
def type_text(element_id: str, text: str):
    """
    Вводит текст в поле ввода.
    """
    pass

@tool
def navigate(url: str):
    """
    Переходит по указанному URL. Используй абсолютные ссылки (начиная с https://).
    """
    pass

# Тот самый список, на который ругается Python. 
# Мы импортируем его в graph.py, чтобы привязать к модели.
browser_tools = [click_element, type_text, navigate]