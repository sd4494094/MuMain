using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using MUnique.Client.Library;

var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var port = ((IPEndPoint)listener.LocalEndpoint).Port;
try
{
    using var client = TcpConnector.Connect(IPAddress.Loopback.ToString(), port);
    using var peer = listener.AcceptTcpClient();
    client.GetStream().WriteByte(42);
    if (peer.GetStream().ReadByte() != 42)
    {
        throw new InvalidOperationException("The returned connection cannot exchange data.");
    }
}
finally
{
    listener.Stop();
}

try
{
    using var unexpected = TcpConnector.Connect(IPAddress.Loopback.ToString(), port);
    throw new InvalidOperationException("A stopped listener unexpectedly accepted a connection.");
}
catch (SocketException)
{
    Console.WriteLine("Connected/data transfer and connection refusal checks passed.");
}

// The caller supplies a blackholed loopback inside a disposable network namespace.
// Normal CI does not require network administration or contact an external host.
if (args.SequenceEqual(new[] { "--outage" }))
{
    Console.WriteLine("Ready for isolated loopback outage; press Enter after disabling it.");
    Console.ReadLine();
    var elapsed = Stopwatch.StartNew();
    try
    {
        using var unexpected = TcpConnector.Connect(IPAddress.Loopback.ToString(), port);
        throw new InvalidOperationException("An offline loopback unexpectedly accepted a connection.");
    }
    catch (OperationCanceledException)
    {
        if (elapsed.Elapsed < TimeSpan.FromSeconds(2) || elapsed.Elapsed > TimeSpan.FromSeconds(5))
        {
            throw new InvalidOperationException($"Outage cancellation was outside its bound: {elapsed.Elapsed}.");
        }

        Console.WriteLine($"Outage cancelled after {elapsed.Elapsed.TotalSeconds:F3}s.");
    }
}
