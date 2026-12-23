"""部署城市只来自服务端。使用固定的天气响应，不请求外部网络。"""
import json
import time
from unittest.mock import Mock

import pytest

from task_center import office_environment as env


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for key in ('CITY', 'COUNTRY', 'LOCATION', 'WEATHER'):
        monkeypatch.delenv('TASK_CENTER_OFFICE_' + key, raising=False)
    monkeypatch.delenv('TASK_CENTER_OPEN_METEO_API_KEY', raising=False)
    monkeypatch.setattr(env, '_cache', None)
    monkeypatch.setattr(env, 'HTTPSConnection', Mock(side_effect=AssertionError('unexpected network')))


def sample(**fields):
    data = dict(time=int(time.time()), weather_code=63, cloud_cover=90, temperature_2m=12.3)
    return {'current': {**data, **fields}}


def test_no_city_uses_server_time_without_weather_or_external_requests():
    start = int(time.time() * 1000)
    result = env.office_environment()
    assert start <= result.pop('now') <= int(time.time() * 1000)
    assert result == {'city': None, 'refresh_in': 900, 'weather': None}


def test_deployment_uses_city_then_only_coordinates_with_shared_cache(monkeypatch):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', ' 成都 ')
    monkeypatch.setenv('TASK_CENTER_OFFICE_COUNTRY', 'cn')
    site = dict(latitude=30.66, longitude=104.07, timezone='Asia/Shanghai')
    reader = Mock(side_effect=[{'results': [site]}, sample(), sample(weather_code=71)])
    monkeypatch.setattr(env, '_read', reader)
    first = env.office_environment()
    assert first['city'] == '成都'
    assert first['timezone'] == site['timezone']
    assert first['weather']['code'] == 63
    assert first['refresh_in'] == 900
    assert env.office_environment()['weather'] == first['weather']
    assert reader.call_count == 2
    city, weather = reader.call_args_list
    assert city.kwargs == dict(name='成都', count=1, language='zh', countryCode='CN')
    assert weather.kwargs == dict(latitude=30.66, longitude=104.07,
                                  current='weather_code,cloud_cover,temperature_2m', timeformat='unixtime')
    monkeypatch.setattr(env, '_cache', env._Cache(env._cache.config, site, first['weather'], 0))
    assert env.office_environment()['weather']['code'] == 71
    assert reader.call_count == 3
    assert reader.call_args.args == ('api', '/v1/forecast')


def test_offline_location_and_configuration_changes_do_not_mix_cities(monkeypatch):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '城市一')
    monkeypatch.setenv('TASK_CENTER_OFFICE_LOCATION', '30.66, 104.07, Asia/Shanghai')
    monkeypatch.setenv('TASK_CENTER_OFFICE_WEATHER', ' OFF ')
    first = env.office_environment()
    assert first['weather'] is None
    assert first['timezone'] == 'Asia/Shanghai'
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '城市二')
    monkeypatch.setenv('TASK_CENTER_OFFICE_LOCATION', '40.70,-74,America/New_York')
    result = env.office_environment()
    assert result['timezone'] == 'America/New_York'
    assert result['longitude'] == -74
    monkeypatch.delenv('TASK_CENTER_OFFICE_LOCATION')
    assert 'timezone' not in env.office_environment()


@pytest.mark.parametrize('location', [
    'missing', '91,10,UTC', '30,181,UTC', 'nan,0,UTC', '30,10,Invalid/Zone', '30,10,',
])
def test_invalid_configuration_does_not_invent_a_city(monkeypatch, location):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '示例城市')
    monkeypatch.setenv('TASK_CENTER_OFFICE_LOCATION', location)
    result = env.office_environment()
    assert 'latitude' not in result
    assert 'timezone' not in result
    assert result['weather'] is None


@pytest.mark.parametrize('bad', [
    TimeoutError(), {}, {'current': {}}, sample(weather_code=True), sample(weather_code=35.5),
    sample(cloud_cover=101), sample(temperature_2m=None), sample(time=time.time() - 3700),
    sample(time=time.time() + 2000),
])
def test_weather_failure_still_returns_office_timezone_and_retries_later(monkeypatch, bad):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '示例城市')
    monkeypatch.setenv('TASK_CENTER_OFFICE_LOCATION', '30.66,104.07,Asia/Shanghai')
    reader = Mock(side_effect=[bad])
    monkeypatch.setattr(env, '_read', reader)
    result = env.office_environment()
    assert result['timezone'] == 'Asia/Shanghai'
    assert result['weather'] is None
    assert result['refresh_in'] == 180
    assert env.office_environment()['weather'] is None
    reader.assert_called_once()


def test_refresh_in_progress_keeps_other_viewers_responsive(monkeypatch):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '示例城市')
    with env._guard:
        result = env.office_environment()
    assert result['refresh_in'] == 10
    assert result['weather'] is None


def test_weather_host_and_secret_stay_on_the_server(monkeypatch):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '示例城市')
    monkeypatch.setenv('TASK_CENTER_OFFICE_LOCATION', '30.66,104.07,Asia/Shanghai')
    monkeypatch.setenv('TASK_CENTER_OPEN_METEO_API_KEY', 'test-only-placeholder')
    connection = Mock()
    monkeypatch.setattr(env, 'HTTPSConnection', connection)
    response = connection.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps(sample()).encode()
    result = env.office_environment()
    assert result['weather']['temperature'] == 12.3
    assert 'test-only-placeholder' not in repr(result)
    connection.assert_called_once_with('customer-api.open-meteo.com', timeout=3)
    connection.return_value.close.assert_called_once()
