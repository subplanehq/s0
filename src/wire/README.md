# wire: links between machines

**Status, 2026-12-23:** done and tested, on a simulated network and over one computer's own network. Never run between two real machines. Blood's cryptography is unaudited, so machines still need a private network.

## What it promises

- **Only members get in.** A machine is its Ed25519 key, and the cluster state lists the keys. Removing a key closes its connections at once.
- **Mail carries its real sender.** `from.node` is stamped by the receiver, from the key.
- **Changed, lost, repeated or swapped bytes end the connection** before any mail made of them is heard.
- **A copy of a running machine is refused.** The older one is asked first: if it doesn't answer within a second, the newer one is a restart and gets in.
- **Mail can be lost**, when no connection is up, when a queue is full (256 MiB), or when a connection breaks. Whoever asks sets its own time limit.
- **Public addresses are refused**, for listening and for dialing, unless the operator says the network is private.

## How it works

| File | Holds |
|---|---|
| `hand.blood` | The handshake: SIGMA-I with X25519 and Ed25519, and a version check |
| `piece.blood` | AES-256-GCM pieces of up to 64 KiB, with new keys every 4 million pieces |
| `link.blood` | One connection without its socket: queues, long and short mail |
| `rules.blood` | Who may connect, and which of two connections stays |
| `net.blood` | Sockets, dialing, retrying, joining. The only file that does I/O |

**One TCP connection for each class,** rather than one for all with written credit. So uploads never stand in front of reads, not even in the kernel. TCP's own window is the credit: a side that reads slowly slows down that class only. Within a connection, short mail waits for at most one piece of long mail.

## For the server

Beyond the calls listed under "Sockets" in the [build plan](../../docs/build-plan.md):

- `set_state` with every `Msg.State`.
- `wanted` now and then, `look_up` for each name on another thread, and the answer to `found`. Only needed when machines are listed by host name.
- `hold(class, true)` when your own queues for that class are full.
- `take_notes` for the log, and `stats` for `Observe`.

## For `Control`

- A machine that wants to join has a guest number in `from.node`, from `wire.GUEST` up. Answer to that number. It ends with the connection, after a minute at most.
- A guest can only send `Join`, and only with its own key in it. Whether the token is good is for `Control` to say.
- Guests get in only while the cluster state holds a token.
- Before a machine is a member, all its mail goes to the machine it dialed, whatever `to.node` says.
- For a first start from a list, every machine passes the shared secret as `Door.secret`. Once the cluster exists, that opens nothing.

## Speed

Both ends on **one** core of a 2.1 GHz Xeon cloud VM, over loopback, so no real network. Run `src/wire/speed.sh`.

| What | Result |
|---|---|
| Bulk, sealed and opened | 0.94 GB/s |
| Mail of 200 bytes | 1.7 million a second |
| Question and answer | 5 µs median, 11 µs p99 |
| The same during bulk | 1.05 ms median, 1.26 ms p99, 5.5 ms worst |

One core of one machine does only half of the bulk work, so perhaps 1.8 GB/s (derived). That is less than a 25 Gbit/s link can carry. `Wire` runs on one thread; spreading classes over threads is the way to more.

## Limits

- **A copy that reaches machines the original has no connection to gets in there.** Each machine only judges what it sees.
- A machine that hangs keeps its place for up to 5 s, or 1 s if its replacement calls.
- Who may join is limited to 16 at a time, so a stranger on the private network can delay joining while a token is open.
- `model_tests.blood` proves that two machines that dial each other at once settle on one connection, with at most one break and one connection in each direction. The rest is tested by random runs, not proved.
