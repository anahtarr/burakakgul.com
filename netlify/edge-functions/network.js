import { networkOf } from './lib/lookup.js';

// Tells the page whether its visitor comes from a data-centre network, so bot
// visits can be left out of the reports. The address is only compared in
// memory: it is never stored, logged or returned.
export default (request, context) => Response.json(
  { network: networkOf(context.ip) },
  { headers: { 'Cache-Control': 'private, no-store', 'X-Robots-Tag': 'noindex' } },
);

export const config = { path: '/api/network' };
