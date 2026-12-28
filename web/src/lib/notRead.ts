/**
 * Whether something could not be read, also while it is read again: a query that never had an answer forgets its failure
 * for as long as the next try takes. A notice that goes and comes back with every try moves the card below it away from
 * under a finger.
 */
export function notRead(query: { isError: boolean; isPending: boolean; errorUpdateCount: number }): boolean {
  return query.isError || (query.isPending && query.errorUpdateCount > 0);
}
