// <copyright file="TcpConnector.cs" company="MUnique">
// Licensed under the MIT License. See LICENSE file in the project root for full license information.
// </copyright>

namespace MUnique.Client.Library;

using System;
using System.Net.Sockets;
using System.Threading;

/// <summary>
/// Bounds the wait imposed by the native client's synchronous connection API.
/// </summary>
internal static class TcpConnector
{
    private static readonly TimeSpan ConnectTimeout = TimeSpan.FromSeconds(3);

    /// <summary>
    /// Opens a connection, disposing the socket when the attempt fails or times out.
    /// </summary>
    /// <param name="host">The server's host name or address.</param>
    /// <param name="port">The server's TCP port.</param>
    /// <returns>The connected client, owned by the caller.</returns>
    internal static TcpClient Connect(string host, int port)
    {
        var client = new TcpClient();
        try
        {
            using var timeout = new CancellationTokenSource(ConnectTimeout);
            client.ConnectAsync(host, port, timeout.Token).AsTask().GetAwaiter().GetResult();
            return client;
        }
        catch
        {
            client.Dispose();
            throw;
        }
    }
}
