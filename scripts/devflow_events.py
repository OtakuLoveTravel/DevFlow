"""拉取一页授权事件，先存本地收件箱再确认。只接受 HTTPS 或本机 HTTP。"""
import argparse
from contextlib import closing
import http.client
import json
import os
import sqlite3
from urllib.parse import urlsplit
from uuid import UUID


def consume(db, request, subscription):
    path = f'/api/v1/integrations/{UUID(subscription)}/events'
    page = request('GET', path)
    if page.get('version') != 1:
        raise ValueError('无法识别事件版本')
    db.execute('CREATE TABLE IF NOT EXISTS inbox (subscription TEXT, event TEXT, task TEXT, '
               'action TEXT, created TEXT, PRIMARY KEY(subscription, event))')
    count = 0
    for item in page['items']:
        event = UUID(item['id']).hex
        with db:
            db.execute('INSERT INTO inbox VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING',
                       (subscription, event, item['task_id'], item['action'], item['created_at']))
        if request('POST', path + '/' + event + '/ack').get('ok') is not True:
            raise ValueError('事件确认失败')
        count += 1
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('origin')
    parser.add_argument('subscription')
    parser.add_argument('inbox')
    args = parser.parse_args()
    site = urlsplit(args.origin)
    if not site.hostname or site.username or site.path not in ('', '/') or site.query or site.fragment:
        parser.error('请提供站点根地址')
    transport = http.client.HTTPSConnection
    if site.scheme == 'http' and site.hostname in ('localhost', '127.0.0.1', '::1'):
        transport = http.client.HTTPConnection
    elif site.scheme != 'https':
        parser.error('需要 HTTPS 或本机 HTTP')
    token = os.environ['DEVFLOW_EVENT_TOKEN']

    def request(method, path):
        with closing(transport(site.hostname, site.port, timeout=10)) as connection:
            connection.request(method, path, headers={'Authorization': 'Bearer ' + token})
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError(f'HTTP {response.status}，已停止拉取')
            return json.load(response)

    with closing(sqlite3.connect(args.inbox)) as db:
        print(f'已确认 {consume(db, request, args.subscription)} 条事件')


if __name__ == '__main__':
    main()
