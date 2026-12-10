from aiogram.fsm.state import State, StatesGroup


class SearchStates(StatesGroup):
    query = State()


class AiStates(StatesGroup):
    chat = State()


class LeadStates(StatesGroup):
    vin = State()
    name = State()
    phone = State()
    store = State()
    comment = State()
    confirm = State()
