const workerResultLabels = {
  'success': 'Справился',
  'fail': 'Не справился',
  'excellent': 'Справился хорошо',
  'good': 'С нареканиями',
};

const workerResultDeltas = {
  'success': 1,
  'fail': -2,
  'excellent': 2,
  'good': -1,
};

Set<String> unratedOrderWorkers(Map<String, dynamic> order) {
  final fromServer = order['unrated_worker_ids'];
  if (fromServer is List) {
    return fromServer.map((id) => id.toString()).toSet();
  }

  final assigned = order['assigned_worker_ids'] as List? ?? const [];
  final reviews = order['worker_reviews'] as Map? ?? const {};
  final rated = {
    for (final entry in reviews.entries)
      if (entry.value is Map &&
          workerResultDeltas.containsKey(entry.value['result']))
        entry.key.toString(),
  };
  return assigned.map((id) => id.toString()).toSet().difference(rated);
}
