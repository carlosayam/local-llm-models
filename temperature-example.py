from typing import Any, List, get_type_hints
from dataclasses import dataclass, asdict, is_dataclass
from enum import StrEnum, auto

import click
import openai
import json
import inspect
import readline
import os
import atexit
import random

from openai.types.chat import ChatCompletion
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_message_tool_call import ChatCompletionMessageToolCallUnion

from transformers.utils import get_json_schema


openai.base_url = "http://localhost:11434/v1/"
openai.api_key = ''

#
# -- Tools available to the Agent
#

class Weather(StrEnum):
    """A simple weather description, e.g. sunny, rainy, etc."""
    sunny = auto()
    rainy = auto()
    windy = auto()
    stormy = auto()
    cloudy = auto()


@dataclass
class WeatherData:
    """A description of the weather.

    Attributes:
        temperature (float): The temperature in degrees Celsius.
        weather (Weather): A simple weather description, e.g. sunny, rainy, etc.
    """

    temperature: float
    weather: Weather

    def __str__(self):
        return f"temperature: {self.temperature} degrees Celsius; weather: {self.weather}"


def get_current_weather(city: str, state: str) -> WeatherData | str:
    """
    Gets the current weather in a given location in Australia in degrees celsius.

    Args:
        city: The city and state in Australia, e.g. "Sydney"
        state: The state in Australia, e.g. "NSW"

    Returns:
        a WeatherData object or error message
    """
    ranges = dict(
        sydney=(-2,35),
        canberra=(-10,32),
        melbourne=(-5,37),
        brisbane=(5,38),
        perth=(5,38),
        adelaide=(0,42),
        hobart=(-5,30),
    )
    try:
        temperature = random.randint(*ranges[city.lower()])
        weather = random.choices(list(Weather))[0]
        return WeatherData(temperature=temperature, weather=weather)
    except KeyError:
        raise ValueError(f"Invalid city: {city}")


def subtract(a: int, b: int) -> int:
    """
    Calculates the difference between two numbers.

    Args:
      a: The first number
      b: The second number

    Return:
        the difference between the two numbers, a - b
    """
    return a - b


TOOLS = dict(
    get_current_weather=get_current_weather,
    subtract=subtract,
)

@click.command()
@click.option('--model', default='gemma4:e4b')
def main(model):
    fun1_schema = get_json_schema(get_current_weather)
    fun1_schema['function']['return']['description'] = inspect.getdoc(WeatherData) + " or error message."
    fun2_schema = get_json_schema(subtract)
    tools = [fun1_schema, fun2_schema]
    messages = []
    print('What can I do for you?')
    while True:
        user_prompt = input('> ')
        if user_prompt.strip() in ['/quit', '/bye', '/exit']:
            print('Goodbye')
            return
        if user_prompt == '/clear':
            messages = []
            continue
        if user_prompt == '/debug':
            print('Debug mode')
            for ix, item in enumerate(messages):
                print(ix,':', item)
            continue
        messages.append({
            'role': 'user',
            'content': user_prompt,
        })
        send, max_loop, tool_cache = True, 64, {}
        while send:
            messages, resend = call_model(model, tools, messages, tool_cache)
            max_loop -= 1
            send = max_loop > 0 and resend


def call_model(model: str, tools: List[Any], messages: list[dict[str, Any]], tool_cache) -> list[dict[str, Any]]:
    response: ChatCompletion = openai.chat.completions.create(
        model=model,
        messages=messages,
        tools=tools,
        stream=False,
        reasoning_effort="none",
    )
    resend = False
    completion: Choice
    for completion in response.choices:
        tool_calls = getattr(completion.message, 'tool_calls', [])
        if tool_calls:
            resend = process_tool_calls(tool_calls, messages, tool_cache)
        else:
            message = completion.message.content
            print('. ', message)
            messages.append({
                'role': 'assistant',
                'content': message,
            })
    return messages, resend


def process_tool_calls(tool_calls, messages, tool_cache):
    resend = False
    tool_call: ChatCompletionMessageToolCallUnion
    for tool_call in tool_calls:
        function_name, arguments = tool_call.function.name, tool_call.function.arguments
        cache_key = f'{function_name}:{arguments}'
        if cache_key in tool_cache:
            print('Tool Call Cache hit; not appending results')
            continue
        if function_name in TOOLS:
            try:
                kwargs = json.loads(arguments)
                answer = TOOLS[function_name](**kwargs)
                if type(answer) != str:
                    answer = str(answer)
            except Exception as ex:
                print(f'ERROR TOOL: {function_name}, EX: {ex}')
                answer = f'Tool call failed: {function_name}'
        else:
            answer = f'Tool call failed: {function_name} does not exist'
        print(tool_call.type, function_name, '(', tool_call.function.arguments, '):\n', answer, '\n')
        resend = True
        tool_cache[cache_key] = answer
        messages.append({
            'role': 'assistant',
            'tool_call_id': tool_call.id,
            'tool_calls': [{'function': {'name': function_name, 'arguments': arguments}}],
        })
        messages.append({
            'role': 'tool',
            'tool_call_id': tool_call.id,
            'name': function_name,
            'content': answer,
        })
    return resend


def setup_history():
    """Setup the history for this application."""
    histfile = os.path.join(os.path.expanduser("~"), ".temperature-history")
    try:
        readline.read_history_file(histfile)
        readline.set_history_length(1000)
    except FileNotFoundError:
        pass
    atexit.register(readline.write_history_file, histfile)

if __name__ == "__main__":
    setup_history()
    main()
