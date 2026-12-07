import json
import logging
import os
import sys
import threading
import time

from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
from psycopg2.extras import RealDictCursor

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('devops-task-board')
logger.setLevel(logging.INFO)

ROOT = Path(__file__).resolve().parent
DATABASE_URL = os.environ.get('DATABASE_URL')

TASKS = [
    {'id': 1, 'title': 'Build Docker image', 'done': True},
    {'id': 2, 'title': 'Deploy application to Kubernetes', 'done': False},
    {'id': 3, 'title': 'Configure Prometheus monitoring', 'done': False},
]

LOCK = threading.Lock()
NEXT_ID = 4

HTTP_REQUESTS = Counter(
    'taskboard_http_requests_total',
    'Total HTTP requests',
    ['method', 'endpoint', 'status']
)

HTTP_REQUEST_DURATION = Histogram(
    'taskboard_http_request_duration_seconds',
    'HTTP request duration in seconds',
    ['method', 'endpoint']
)


def get_db_connection():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=3
    )


def initialize_database():
    """Create the tasks table and seed initial tasks if it is empty."""
    with closing(get_db_connection()) as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS tasks (
                        id SERIAL PRIMARY KEY,
                        title VARCHAR(120) NOT NULL,
                        done BOOLEAN NOT NULL DEFAULT FALSE
                    )
                """)

                cursor.execute("SELECT COUNT(*) FROM tasks")
                count = cursor.fetchone()[0]

                if count == 0:
                    cursor.executemany(
                        """
                        INSERT INTO tasks (id, title, done)
                        VALUES (%s, %s, %s)
                        """,
                        [
                            (1, 'Build Docker image', True),
                            (2, 'Deploy application to Kubernetes', False),
                            (3, 'Configure Prometheus monitoring', False)
                        ]
                    )

                    cursor.execute("""
                        SELECT setval(
                            pg_get_serial_sequence('tasks', 'id'),
                            COALESCE((SELECT MAX(id) FROM tasks), 1),
                            true
                        )
                    """)

    logger.info('PostgreSQL database initialized successfully')



def initialize_database_with_retry(max_attempts=10, initial_delay=2, max_delay=30):
    """Retry database initialization when PostgreSQL is temporarily unavailable."""
    for attempt in range(1, max_attempts + 1):
        try:
            initialize_database()
            return
        except psycopg2.OperationalError as exc:
            if attempt == max_attempts:
                logger.exception(
                    "Database initialization failed after %s attempts",
                    max_attempts
                )
                raise

            delay = min(initial_delay * (2 ** (attempt - 1)), max_delay)
            logger.warning(
                "Database unavailable (attempt %s/%s): %s. "
                "Retrying in %s seconds",
                attempt, max_attempts, exc, delay
            )
            time.sleep(delay)


def database_is_ready():
    try:
        with closing(get_db_connection()) as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
                cursor.fetchone()
        return True
    except psycopg2.Error:
        logger.exception('PostgreSQL readiness check failed')
        return False


class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        logger.info('%s %s', self.address_string(), fmt % args)

    def send_bytes(
        self,
        code,
        body,
        content_type='application/json; charset=utf-8'
    ):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def respond(self, code, obj):
        self.send_bytes(code, json.dumps(obj).encode('utf-8'))

    def read_json(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 4096:
                return None
            obj = json.loads(self.rfile.read(size))
            return obj if isinstance(obj, dict) else None
        except (ValueError, json.JSONDecodeError):
            return None

    def _handle_get(self):
        path = urlparse(self.path).path

        if path == '/healthcheck':
            return self.respond(
                200,
                {
                    'status': 'healthy',
                    'timestamp': datetime.now(timezone.utc).isoformat()
                }
            )

        if path == '/readyz':
            if DATABASE_URL and not database_is_ready():
                return self.respond(
                    503,
                    {
                        'status': 'not_ready',
                        'error': 'PostgreSQL is unavailable'
                    }
                )

            return self.respond(
                200,
                {
                    'status': 'ready',
                    'timestamp': datetime.now(timezone.utc).isoformat()
                }
            )

        if path == '/api/tasks':
            if DATABASE_URL:
                try:
                    with closing(get_db_connection()) as connection:
                        with connection.cursor(
                            cursor_factory=RealDictCursor
                        ) as cursor:
                            cursor.execute(
                                'SELECT id, title, done FROM tasks ORDER BY id'
                            )
                            tasks = [dict(task) for task in cursor.fetchall()]
                    return self.respond(200, {'tasks': tasks})
                except psycopg2.Error:
                    logger.exception('Failed to retrieve tasks from PostgreSQL')
                    return self.respond(
                        503,
                        {'error': 'Database temporarily unavailable'}
                    )

            with LOCK:
                tasks = [dict(task) for task in TASKS]
            return self.respond(200, {'tasks': tasks})

        files = {
            '/': ('index.html', 'text/html; charset=utf-8'),
            '/static/styles.css': (
                'static/styles.css',
                'text/css; charset=utf-8'
            ),
            '/static/app.js': (
                'static/app.js',
                'application/javascript; charset=utf-8'
            ),
            '/static/images/logo.svg': (
                'static/images/logo.svg',
                'image/svg+xml'
            ),
            '/static/images/empty-state.svg': (
                'static/images/empty-state.svg',
                'image/svg+xml'
            )
        }

        if path not in files:
            return self.respond(404, {'error': 'Not found'})

        filename, content_type = files[path]
        return self.send_bytes(
            200,
            (ROOT / filename).read_bytes(),
            content_type
        )

    def _handle_post(self):
        global NEXT_ID

        if urlparse(self.path).path != '/api/tasks':
            return self.respond(404, {'error': 'Not found'})

        obj = self.read_json()
        title = obj.get('title') if obj else None

        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title.strip()) > 120
        ):
            return self.respond(
                400,
                {'error': 'Title must contain 1–120 characters'}
            )

        title = title.strip()

        if DATABASE_URL:
            try:
                with closing(get_db_connection()) as connection:
                    with connection:
                        with connection.cursor(
                            cursor_factory=RealDictCursor
                        ) as cursor:
                            cursor.execute(
                                """
                                INSERT INTO tasks (title, done)
                                VALUES (%s, FALSE)
                                RETURNING id, title, done
                                """,
                                (title,)
                            )
                            task = dict(cursor.fetchone())

                logger.info('Created task id=%s', task['id'])
                return self.respond(201, task)

            except psycopg2.Error:
                logger.exception('Failed to create task in PostgreSQL')
                return self.respond(
                    503,
                    {'error': 'Database temporarily unavailable'}
                )

        with LOCK:
            task = {
                'id': NEXT_ID,
                'title': title,
                'done': False
            }
            NEXT_ID += 1
            TASKS.append(task)

        logger.info('Created task id=%s', task['id'])
        return self.respond(201, task)

    def _handle_patch(self):
        path = urlparse(self.path).path

        if not path.startswith('/api/tasks/'):
            return self.respond(404, {'error': 'Not found'})

        try:
            task_id = int(path.rsplit('/', 1)[-1])
        except ValueError:
            return self.respond(404, {'error': 'Not found'})

        obj = self.read_json()

        if not obj or not isinstance(obj.get('done'), bool):
            return self.respond(
                400,
                {'error': 'done must be boolean'}
            )

        if DATABASE_URL:
            try:
                with closing(get_db_connection()) as connection:
                    with connection:
                        with connection.cursor(
                            cursor_factory=RealDictCursor
                        ) as cursor:
                            cursor.execute(
                                """
                                UPDATE tasks
                                SET done = %s
                                WHERE id = %s
                                RETURNING id, title, done
                                """,
                                (obj['done'], task_id)
                            )
                            task = cursor.fetchone()

                if task:
                    return self.respond(200, dict(task))
                return self.respond(404, {'error': 'Task not found'})

            except psycopg2.Error:
                logger.exception('Failed to update task in PostgreSQL')
                return self.respond(
                    503,
                    {'error': 'Database temporarily unavailable'}
                )

        with LOCK:
            for task in TASKS:
                if task['id'] == task_id:
                    task['done'] = obj['done']
                    return self.respond(200, dict(task))

        return self.respond(404, {'error': 'Task not found'})

    def _handle_delete(self):
        path = urlparse(self.path).path

        if not path.startswith('/api/tasks/'):
            return self.respond(404, {'error': 'Not found'})

        try:
            task_id = int(path.rsplit('/', 1)[-1])
        except ValueError:
            return self.respond(404, {'error': 'Not found'})

        if DATABASE_URL:
            try:
                with closing(get_db_connection()) as connection:
                    with connection:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                DELETE FROM tasks
                                WHERE id = %s
                                RETURNING id
                                """,
                                (task_id,)
                            )
                            deleted = cursor.fetchone()

                if deleted:
                    return self.respond(200, {'deleted': task_id})
                return self.respond(404, {'error': 'Task not found'})

            except psycopg2.Error:
                logger.exception('Failed to delete task from PostgreSQL')
                return self.respond(
                    503,
                    {'error': 'Database temporarily unavailable'}
                )

        with LOCK:
            for index, task in enumerate(TASKS):
                if task['id'] == task_id:
                    TASKS.pop(index)
                    return self.respond(
                        200,
                        {'deleted': task_id}
                    )

        return self.respond(404, {'error': 'Task not found'})


    def _observe_request(self, method, handler):
        start = time.perf_counter()
        original_send_response = self.send_response
        status = {'code': 500}

        def tracked_send_response(code, message=None):
            status['code'] = code
            return original_send_response(code, message)

        self.send_response = tracked_send_response
        try:
            return handler()
        finally:
            self.send_response = original_send_response
            path = urlparse(self.path).path
            endpoint = (
                '/api/tasks/{id}'
                if path.startswith('/api/tasks/')
                else path
            )
            HTTP_REQUESTS.labels(
                method, endpoint, str(status['code'])
            ).inc()
            HTTP_REQUEST_DURATION.labels(
                method, endpoint
            ).observe(time.perf_counter() - start)

    def do_GET(self):
        if urlparse(self.path).path == '/metrics':
            return self.send_bytes(
                200, generate_latest(), CONTENT_TYPE_LATEST
            )
        return self._observe_request('GET', self._handle_get)

    def do_POST(self):
        return self._observe_request('POST', self._handle_post)

    def do_PATCH(self):
        return self._observe_request('PATCH', self._handle_patch)

    def do_DELETE(self):
        return self._observe_request('DELETE', self._handle_delete)



if __name__ == '__main__':
    if DATABASE_URL:
        initialize_database_with_retry()
    else:
        logger.info('DATABASE_URL not configured; using in-memory storage')

    port = int(os.environ.get('PORT', '8080'))

    server = ThreadingHTTPServer(
        ('0.0.0.0', port),  # nosec B104
        Handler
    )

    logger.info(
        'DevOps Task Board listening on port %s',
        port
    )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
